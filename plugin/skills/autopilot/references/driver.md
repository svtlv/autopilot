# Driver Reference

The installed `autopilot` command (the CLI, released from the `cli/` folder of the
repository) wraps the plan runner CLI (`ralphex.windows` or `ralphex`, found on `PATH`;
override with `AUTOPILOT_CLI`). It needs Python 3.9+ and only the standard library.
When it fails with a Python error (for example a `SyntaxError` or a missing
standard-library name), tell the user to update Python to the latest stable
version.

Autopilot reads four sections of its config: the response times (`[timeouts]`,
`AUTOPILOT_TIMEOUTS`), the models of a decision model in a repository with no
router (`[decision]`, see "Routing of a Decision Model"), the limit of active
stories of an epic (`[epic]`, see "The Limit of Active Stories") and the retry limits of
the steps and of the long waits (`[limits]`, see "The Retry Limits"). The user config can
also have `[bus]` with the key `dir`: an absolute folder for the message bus of the computer.
In a repository config, this key has no effect. Names, the update check, waking and the
stall and heartbeat times are fixed. When one config file cannot be read (not UTF-8, not a
regular file or over 1 MiB), the story limit and the decision model are the built-in ones,
and `config-summary` names the file. A command that
needs a response time fails: a built-in timer must not replace a `never` of the
user. Other `AUTOPILOT_*` timing
variables in the code are test hooks, not settings. Autopilot has one path: the
driver runs each flow itself, with no worker of the chat. The conductor runs the design stage, the
story stages and the end stages of an epic ("The Conductor", "The Story
Stages", "The End Stages") and the stages of a SIMPLE flow ("The SIMPLE
Stages").

The chat of a flow only starts the flow, watches `flow next`, shows the queue
questions and the update lines, records the change requests and shows the
final report of the driver ("The Decision Model", "Change Requests", "The Report Line"). `flow recover` reports
a lost session and a dead conductor, and the watchdog starts the conductor
again ("The Watchdog").
A flow no longer has the `WORKER NEEDED` line or a worker restart.
A terminal can do the work of the chat with no model: `flow watch` ("The
Terminal Flow").

```
agent ──► autopilot plan|run ──► detached supervisor ──► runner CLI
  ▲                                │  stdin pipe, fzf/editor shims
  │                                ▼
  └──── autopilot next ◄──── state.json + output.log (session dir)
  └──── autopilot answer ───► inbox/  ──► supervisor ──► CLI stdin
```
**Note:** the agent never holds the CLI open. The supervisor keeps it alive
between tool calls; the agent watches with `next` and replies with `answer`.

The skills call it as `AP <command>`. `AP` is the absolute path that
`python3 <skill-dir>/../../scripts/find_cli.py where` prints (`py -3` on Windows when
`python3` is missing; `<skill-dir>` is the folder of the active `SKILL.md`). The finder
searches the `PATH` folders and the install folders, never runs a file of the repository and
checks the version of the CLI against `scripts/cli-versions.json`. A skill runs it once and
then runs the printed path directly. Every command prints one JSON
object, except `config-show`, plain `doctor` and `--version`. Errors print
`{"error": "..."}` and exit 1.

On Windows, follow `windows.md` for PowerShell commands, the native
wrapper pair, Python selection and review-skip recovery.

## Commands

| Command | Purpose |
|---|---|
| `--version` | Print `autopilot <version>` (one line, plain text, no JSON) and exit 0. The version is the one line of `data/VERSION` in the CLI package (`resources.cli_version`), for example `autopilot 1.0.0`; a copy with no version file prints `autopilot unknown`. It reads no state and no plugin manifest. The plugin has its own version line. |
| `guide [decision-model\|design-format]` | Print one long text of the CLI from its data folder (`cli/autopilot_driver/data/`). `guide decision-model` prints the rules of a decision model (one section per event); `guide design-format` prints the epic format (its parts, the story rules and the conversion of an svtlv design). With no topic it lists the topics. An unknown topic prints the list on stderr and exits 2. It reads no state and no plugin file. The wrapper templates are no topic: `install-wrapper` installs them. A decision-model job never lists this command: its job file holds both texts already |
| `doctor --json [--latest] [--updates] [--skip-updates [NAME[=VERSION]...]] [--plugin-version V] [--plugin-host claude\|codex] [--plugin-marketplace M] [--setup [--repo-tools FILE\|-]] [-- CLI ARGS]` | `cli.plan_review` (the runner reviews plans: v1.7.0-windows.4 or newer), `cli.design` (the runner has the design step that an epic needs: v1.7.0-windows.7 or newer; `null` when the version is unknown; the test-only variable `AUTOPILOT_DESIGN=0|1` overrides it), `cli.session_resume` (`yes`, `no` or `unknown`: a restarted runner resumes the interrupted session, see "The Session Resume"), `cli.review_resume` (`reviews.md`), `cli_config.executor` and `cli_config.spec_problems` (phase specs naming the other executor's models), `cli_config.phase_sources` (for each phase model key that a config file sets: `local`, `global` or `default`), `host` hint (name, sandboxed, network_disabled) and `state_dir`, `bus` (the state of the message bus, see "The Message Bus"), `bus_hook` (whether the chat hook of the plugin ran, see "The Hook of the Plugin"), tools, versions, config locations, effective runner settings, `router_config` (with the key state of `classifier`: `provider`, `provider_source`, `repo_provider`, `key_set`, `key_source`, `env_key_set`; never the key), repo cleanliness, active sessions, `docs_layout` (the `layout` output, null outside a repository), plus `missing_tools` (the runner, or the router when the repository needs it, not installed), `setup_incomplete` (no key, also with no agrouter, with the provider and the file; no repo config; a notification setting that stops every run; an old generated Codex wrapper) for the setup gate in `preflight.md`, and `warnings` (lines to show and ask nothing, for example a hand-written Codex wrapper that may drop arguments, a setting that breaks the session resume, a problem of the message bus, or a secret file that other users can read) and `notes` (lines to know, with nothing to change: model pins and each `[limits]` key with no effect yet; `warnings` also has each bad or unknown `[limits]` key). The setup fields are `setup_case`, `setup_gate`, `tool_check`, `notify` and `readable_secret_files`: see "The Setup State of doctor". `--setup` also runs each version and login check of the tool groups, and reads each version again (without it a version comes from the cache: see "The Config Changes"); `--repo-tools` (only with `--setup`, the list of `tools --list`) adds the repository tools. `--latest` asks GitHub for the newest releases (`latest`). `--updates` does the same at most once in 24 hours (cached in the state directory) and adds `updates` (installed tools with a newer release: `tool`, `installed`, `latest`; for the runner and the router `via` = brew/package/script/go (an old `go install` copy)/null and `other_copies` later on `PATH`), `updates_skipped` and `updates_check` (`fresh`, `cached` or `offline`). The entry `autopilot` (with `path` and `via` = brew/script/null) compares this CLI with the newest full release `vX.Y.Z` of `svtlv/autopilot`; a release with a higher major version has `new_major: true` ("A New Major Version" in `preflight.md`). The entry `plugin` needs `--plugin-version`: it compares it with `plugin.json` on `master` and has `host`, `marketplace` and `commands`; with no command (an unknown host or marketplace), it has a `note` that names `install.md`. `--plugin-host` and `--plugin-marketplace` say what loaded the plugin (`find_cli.py plugin`). The CLI reads no file of the plugin. `--skip-updates` stops offering the releases reported now; with names (the `tool` values), only those of these tools. `NAME=VERSION` skips that `latest` value, also when a newer release is out; that newer one stays in `updates`. A release lower than a skipped one is not offered. The cache keeps each skipped release, so a late skip of an older release removes no other skip. With a disabled network, `--skip-updates` still records the skip, from the releases of the cache. When the cache does not take the skip (a busy lock, a failed read or a failed write), the report has `updates_skip_error` and `updates_skipped` does not list that release. The report also has `updates_skip_error` for a name with no `=VERSION` whose newest release is not known (no lookup and no cache): that name is not skipped, and each other release of the command is. The field `autopilot` (`version`, `path`, `via`) is always there, the field `plugin` (`version`, `host`, `marketplace`) only with `--plugin-version`. `cli.via` and `router.via` tell how each tool was installed. `active_sessions_all` lists the live sessions of all repositories with `session`, `kind` and `status` only (`active_sessions`: only this one, with each field). `supervisor_launch` has `preferred` (the method a new launch tries first, from the tools found; no job starts) and a `note`: a tool can be present and still fail (for example `systemd-run` with no user bus), so the method that a session recorded is the real one. `sessions` lists each active session with its recorded `method` and `label`, its `host_vars` (empty when the environment is clean), its `kept_account_vars` (names only, never values) and its `sleep_guard`; a session from before the launch record shows `method: null`. `sleep_guard` has `tool`, `available`, `reason` (why a guard failed in an active session, else why this system has no tool) and a `note`: the assertion does not stop a sleep that the user starts (lid close, sleep command). `watchdog` is the output of `watchdog status`; its `start_error` is the last error of a watchdog start. `wake` is about a usage limit of the chat: `auto_continue` (always `unconfirmed`: no host can be asked whether it continues a limited chat), `fallback` (the first wake target of this terminal, "The Wake Targets": `tab`, `agent`, `notification` or `none`) and `text`, the one line for the user. The check sends nothing. |
| `plan (--desc TEXT \| --flow ID --step N) [--flow ID] [--max-restarts N] [--no-context] [-- CLI ARGS]` | Start plan creation (`--plan TEXT`), with the runner's plan review after the plan file is written; new work passes the gate first (see "The Gate for New Work"). Default restarts: `plan_retries` of `[limits]` (2). Prints `session`, `flow` and `plan_review` (false: the runner is too old to review plans). The runner gets TEXT plus one context line: read the context files of `layout` before planning, and the side-finding rule (fix a small issue in scope now, else write a backlog item in `docs/backlog/`). It also gets one fixed request for the parts that the explanation of the plan needs (`plancmd.OWNER_PARTS`, "The SIMPLE Stages"), and before it one fixed line with the rules of the team chat ("The Agents on the Bus"). The session keeps TEXT as its `target` and the files in `context`. `--no-context` leaves only the context line out. `--step N` (with `--flow`) plans one story of the flow's design: without `--desc`, TEXT comes from the design (one line: the epic path, the story id and title, its scope, cut at 2000 characters, `Depends on`, `Done when`, and the rows of the Open questions tables assigned to the story: by a Step or Story column, else by a `Step <id>` or `Story <id>` mention); the session keeps `step` and `design`. A session of a flow with `flow.json` takes the owner chat and tab from it, so the orchestrator chat stays the owner when the conductor starts the session. |
| `classifier [--provider typesafe\|openai]` | The classifier of agrouter in the global router config (`AGROUTER_CONFIG_DIR`, else `~/.config/agrouter/config`). It never prints a key. Prints `ok`, `path`, `exists`, `changed`, `section` (`classifier.<provider>`), `line` (the active `api_key` line of that section, else null), `editor` (`nano +<line> <path>`, else `vim` or `vi`, null with none of them; `notepad "<path>"` on Windows), `provider`, `provider_source` (`repository`, `global` or `default`), `repo_provider`, `key_set`, `key_source` (`env`, `config` or null; `AGROUTER_CLASSIFIER_API_KEY` wins over a config key) and `env_key_set`. Without `--provider` it only reads, also with no agrouter. With `--provider` it makes the `api_key` line of that provider active, and `section` and `line` name that provider. For `openai` it also makes `[agrouter] classifier_provider` active. `typesafe` is the built-in value, so it only changes a `classifier_provider` line that is active already. When the repository file selects this provider already (`repo_provider`), it changes no `classifier_provider` line: the other repositories keep their provider. A missing or empty file gets the full commented template of agrouter with only these lines active, mode 0600, in a folder with mode 0700. A template with no active line is activated in place. Any other file gets only the missing lines: each other line and its line end stay. An active `classifier_provider` of another provider changes; the old key stays. A missing or empty file with no agrouter changes nothing: exit code 1 with `ok` false, `error: "agrouter_missing"`, `path` and `fix`. It refuses to write a file inside a Git repository: edit that file by hand. |
| `notifications [--prepare\|--on\|--off\|--test CHANNEL]` | The notification channels of ralphex (`telegram`, `slack`, `email`, `webhook`, `custom`) in the global runner config (`RALPHEX_CONFIG_DIR`, else `~/.config/ralphex/config`). It never prints a value. It is not `notify`, the desktop notification. It reads as ralphex does: a key ends at `=` or `:`, a repository value replaces the global one, and an empty repository line replaces only `notify_channels`, `notify_email_to` and `notify_webhook_urls`. Prints `ok`, `path`, `exists`, `changed`, `on` (the channels that are on here), `unknown` (other names in `notify_channels`; text that is not a name shows as `<not a name>`), `channels` (for each channel `on` and `missing`, the needed keys with no value), `repo_path` and `repo_overrides` (the `notify_*` keys of the repository file that replace global values). `--prepare` adds the empty value lines of the channel (for `email` also `notify_smtp_username` and `notify_smtp_password`; `notify_smtp_port` and `notify_smtp_starttls` stay commented, because an empty line of one stops ralphex), makes the file mode 0600 and adds `lines` (key to line number) and `editor` (at the first missing value). `--on` adds the channel to `notify_channels` only when each needed value is in the global file and the repository file does not remove it; else exit code 1 with `ok` false, `error: "missing_values"`, `channel` and `missing`. `--off` takes the channel out of the global `notify_channels` and keeps its values; a repository `notify_channels` can still turn it on. The write rules are those of `classifier`: the commented template for a missing or empty file, only missing lines in other files, no file inside a Git repository. A missing or empty file with no ralphex.windows changes nothing: `error: "ralphex_missing"` with `path` and `fix`. `--test` sends one test message on the channel, in one attempt, and writes no file. It reads only the global file, so a repository chooses no address and no script; the channel need not be on. Success adds `sent` (the channel). Exit code 1 with `error`: `missing_values` (as `--on`), `bad_values` (`keys`: `notify_timeout_ms`, `notify_smtp_port` or `notify_smtp_starttls` that ralphex cannot parse) or `send_failed` (`detail`: the reason, with no secret and no URL). The timeout is `notify_timeout_ms` (unset or 0: 10 seconds, at most 10 minutes). It sends as a run does: a Telegram chat that is not a number gets an `@`; a Slack value that does not start with `C` or `U` is looked up as a public channel name; each webhook URL gets one POST of plain text (`http` and `https` only, no redirect); email uses port 25 when `notify_smtp_port` is not set and STARTTLS only when it is on, and it refuses a login without TLS to a host other than localhost; the custom script gets the result JSON of ralphex on stdin (`mode` is `test`) and exit code 0 means success. The script runs in a new empty folder; a relative path is refused. |
| `tools [--list FILE\|-]` | The tools of the three setup groups. It installs nothing and writes no config file; it reads the versions of the runner, the router and Codex again into the cache. Prints `ok`, `system` (`darwin`, `linux` or `win32`), `package_manager` (`brew`, `winget`; on Linux `apt-get`, `dnf`, `pacman`, `zypper`, `apk` or `brew`; null with none), `repo`, `remote` (`github`, `gitlab` or null) and `tools`. `group` of a tool is `autopilot` (`ralphex.windows` or `ralphex`, `AUTOPILOT_CLI` first; `agrouter`; `git`; `python` 3.9 or newer), `agents` (`claude`, `codex` 0.130.0 or newer, and `gh` or `glab` for the host of the remote; neither without a remote) or `repository` (the entries of `--list`; empty without it, because the driver finds no tool from a file name). Each tool has `name` (the tool that setup means; for a repository entry its command), `command`, `why`, `source`, `needed`, `found`, `repo_only`, `path`, `starts` (true, false or null: it cannot tell), `version`, `versions`, `wanted`, `fits`, `login`, `install`, `note` and `link` (the official page; null for a repository tool). `needed` is true for ralphex, Git and Python; for agrouter, unless the repository has a `.ralphex/config` and does not use agrouter; for the executor agent, or for `codex` when Claude is not usable and the Codex fallback is possible; for `claude` and `codex` when neither is usable (one is sufficient); for each repository tool; never for `gh` or `glab`. `login` is true, false or null (the driver cannot check it: a sandbox without network, an unreadable `claude auth status`, a timeout, a Codex that is too old) and null for a tool with no login. `install` is a command, else null (no package manager, or a repository entry with no `package`); for ralphex and agrouter it is a command of `install.md`, never `go install`. `--list` takes a JSON list of at most 40 entries, from a UTF-8 file (a byte order mark is allowed) or from stdin. An entry has `command` (the only necessary field), `version` (`>=20`, `==8.0.100`, `3.11` or `3.11.x`; any other text gives `fits` null), `version_args` (`--version`, `-version`, `version`, `-V`, `--list-sdks` or `--list-runtimes`), `source`, `why` and `package`. A refused entry has `error` and starts nothing. A file of the repository or of the current folder never starts (`repo_only`). A list that is no JSON list, or that is too long, ends with exit code 1. |
| `setup` | The guide for a person in a terminal. It needs a terminal on stdin: without one it prints the list of the setup commands and exits 2. It runs `setup check`, asks the executor (`claude` is the default), then asks one model question with the two labels of `setupmodels` (1. Agrouter chooses the model for each step (recommended); 2. Fixed models, no Agrouter and no key), shows what the choice writes and asks before it writes. On yes it runs the same write as `setup repo`, then shows the state of `setup user` and the next command. When agrouter or the key is missing for choice 1, it prints each fix and offers choice 2, and it changes to choice 2 only after a yes. An existing repository keeps its choice; a change needs an explicit answer that names `--replace`. It never asks for a key. A skill never calls it. |
| `setup check [--executor claude\|codex] [--models agrouter\|fixed] [--json]` | The first command of the terminal setup. It checks the dependencies and the state of the configs, and installs nothing. With `--models`, the router items count (`agrouter`) or do not count (`fixed`). Without it, the present choice of the repository counts (a repository with its own `.ralphex/config`: routed or fixed), and a new repository has none, so its `items` follow the shared dependencies only. With `--json` it prints one object: `ok` (true when `items` is empty and `ralphex.ok` is true), `case` (`new`, `ready` or `problems`, from `gate.setup_case`), `executor`, `models` (the choice, or null), `choices` (rows `{name, label, needs, ready, missing}`; a `missing` row is `{item, fix}`; the key row names the key step `autopilot classifier --provider <name>` and never holds a key), `tools` (rows `{name, found, version, required, ok, fix}` for ralphex, git, gh, claude, codex and, for choice 1, agrouter; `fix` is the install command of `tools.install_hint`, or null), `ralphex` (`{path, version, plan_review, design, session_resume, review_resume, ok, fix}`: plan review and session resume are required, design is advice for an epic), `configs` (rows `{path, scope, state}`), `items` (the open items of `gate.required_items`) and `model_problems` (`capabilities.spec_problems`). Exit code 0. |
| `setup models [--executor claude\|codex] [--models agrouter\|fixed] [--json]` | Prints the two choices and the values that each writes for one executor or for both. With `--json` it prints `choices` (rows `{name, label, needs}`) and `executors` (`{claude: {agrouter: {phases}, fixed: {phases, decision, review}}, codex: {...}}`); choice 1 shows `:` for each phase key. Exit code 0. |
| `setup repo --executor claude\|codex [--models agrouter\|fixed] [--classifier typesafe\|openai] [--replace] [--json]` | Writes the repository configs of the choice. A new repository (no `.ralphex/config`) needs `--models`, else it refuses with exit 2 and `error: models_needed`. An existing repository keeps its present choice; the other value refuses with `error: choice_exists` unless `--replace` is set (an executor that differs from the active `executor` key refuses with `error: executor_exists` the same way), and `--replace` rewrites the model, command and executor keys only. Choice 2 (`fixed`) writes `.ralphex/config` and `.autopilot/config` (`[decision] <host>_model`) from the data file `fixed-models.json`, and no router file, wrapper or key; a key with an active value stays. `--json` prints `ok`, `executor`, `models`, `classifier`, `changed`, `files` (rows `{path, state}`: `created`, `updated`, `kept` or `pending`), `values`, `missing`, `alternative` and `note`; a model problem of the written config gives `ok: false` and exit 1. Choice 1 (`agrouter`) writes the routed recipe of `config-recipes.md` with the existing code: `.ralphex/config` (`claude_command = agrouter`, `claude_args` with `exec claude --doc=<doc> ... --` and the Claude flags, `:` in the four phase keys, an empty `codex_model` and `codex_reasoning_effort`, the wrapper as `codex_command`, `wait_on_limit = 15m`, `codex_limit_patterns` with the shorter usage-limit pattern and the keys of the executor), `.autopilot/config` (no `[decision]` key), the Codex wrapper (below the repository, whatever the working folder; a wrapper that exists stays) and `.agrouter/config` (`classifier_provider` from `--classifier`, default `typesafe`; the Codex `error_prefix`; the long context keys with the TypeSafe classifier). The docs are `AGENTS.md` (else `CLAUDE.md`) and `README.md`, when they exist; `set-docs` changes them later. With no agrouter, the file that needs its template has the state `pending`, the rest is written, `missing` lists the install command and (with no key set) the key step, and `alternative` is the command of choice 2 (`autopilot setup repo --executor <executor> --models fixed --replace`); the exit code is 0, and a run after the install makes the file. The command never changes to fixed models by itself, writes no global file and no key line, and never reads or prints a key. |
| `setup user [--init] [--json]` | Shows `~/.config/autopilot/config` (`AUTOPILOT_CONFIG`) and its layers. `--init` writes the commented template when the file is missing and never overwrites a file. `--json` prints `ok`, `path`, `exists`, `created` and `layers` (rows `{path, scope, exists}`). Exit code 0. |
| `setup-check [--repo-tools FILE\|-] [--routing] [-- CLI ARGS]` | The final check of setup, in the environment that a new run gets: see "The Final Check". It starts no run, and its push dry run changes nothing on the remote. Without `--routing` it sends no paid request. `--routing` adds one paid router decision when the repository uses the router: agrouter can send the question again after an overload answer, until its short timeout. Prints `ok`, `ready`, `runner_path` (the `PATH` of a run) and `items`, each `{item, required, needed_for, ready, text, fix}` (`needed_for` is `"epic"` for the advice row `epic_runner`, which has `required: false` and takes the version of the runner probe, else `null`). `CLI ARGS` are the runner flags of the request. A list that the driver cannot read ends with exit code 1. It also reads the versions of the runner, the router and Codex again into the cache. |
| `config-changes [--answer ID=applied\|keep]` | The settings that a new tool version changed in its config template, and the settings of the user files that are removed or not valid: see "The Config Changes". This form writes no config file. Prints `ok`, `versions` (`ralphex`, `agrouter` and `autopilot`; null: not installed, no version to read, or `agrouter` in a repository with no router), `answered` (the ids of this call) and `changes`, each `id`, `tool`, `kind` (`new`, `default`, `choice`, `removed` or `invalid`), `section` (empty for a top key), `key` (null for the text of a section), `file` (the user file of a `removed` or `invalid` change, else the global config of the tool), `version`, `old_value`, `new_value` (the built-in values), `old_text`, `new_text` (the comment text of the template) and `candidates` (the new keys that can replace a removed one). No field holds a value of a user file. `--answer` can come more than one time. An id that the call cannot answer stores nothing: exit code 1 with `ok` false, `ids` and `error`: `unknown_change`, or `answer_not_allowed` for `keep` on an `invalid` change. |
| `config-changes --set ID --scope user\|repo (--value V\|--value-stdin\|--comment-out\|--rename KEY) [--write]` | One change into the global file of the tool (`user`) or into the repository file (`repo`): see "The Write of a Change". Without `--write` it writes nothing. Prints `ok`, `id`, `scope`, `file`, `new_file` (the file did not exist or was empty), `written`, `diff` (`- <old line>` and `+ <new line>`, with no secret) and, with `--write`, `open` (the change is still open). A refusal: exit code 1 with `ok` false, `error` and, for most errors, the `key` or the `file`. It holds no value of the user. |
| `flow start [--kind simple\|complex] --task TEXT [--base B] [--plan FILE] [--watch] [-- CLI ARGS]` | A new flow passes the gate first (see "The Gate for New Work"), with the runner flags of the request; `--kind complex` also needs the design step of the runner (the item `epic_runner`) and makes no flow without it. `--plan` names the plan file that is the input of the flow; `flow.json` keeps it as `plan`, and `flow recover` uses it while no session has a plan. Start a flow: the folder `<state>/flows/<flow>/` with `flow.json` (`kind`, `task`, `owner` chat, `tab`, `agent`, `repo`, `base_branch` (default: the current branch), `created`, `state_root`, `stage` (`plan` or `design`; without `--kind`: kind `pending` and stage `triage`, so the triage question has a flow ID for the queue), `state` (`active`, `stopping`, `stopped` or `done`; a flow starts `active`), `design`, `steps`, `workers` (the claim of the conductor), `baseline`, `start_commit`, `cli_args` (the runner flags of the request: the conductor starts the design session with them), `conduct` (true with `--kind`: the launch intent, in the one write of `flow.json`; the watchdog gives a flow that has it and no `conductor.json` a record and a conductor); later also `reported` (the time of the final report), `reopened` and `reopening` (the story IDs from the first write of a reopening to its last write; "The Done State")). It also starts the watchdog when none runs ("The Idle Wake-up"); with a launch intent the request comes before the flow folder exists, so a stop after the one write of `flow.json` still finds a watchdog (it stays 30 minutes without work). `baseline` holds the files that had changes when the flow started; `run --new-worktree --flow` and `place --flow` read it first (then, for a flow without `flow.json`, the first session as in v1). `start_commit` is the commit that the checkout had at that time (null with no commit): the message bus counts no older commit as work of a SIMPLE flow. Prints `flow`, `kind`, `stage`, `repo`, `base_branch`, `state_root` (absolute), `flow_dir`, `baseline_files` and `env` (`AUTOPILOT_STATE_DIR=<absolute state root>`: run each command of the flow with it); with a kind also `conductor` (see `flow kind`). `--watch` is for a terminal ("The Terminal Flow"): it prints a short header (the flow, the kind, the state folder) in place of the JSON and then does the work of `flow watch`, with its exit code. With no kind and no plan file, the watcher asks the triage question. With `--plan` the kind is `simple` and there is no triage, and `--kind complex` is then an `error` that makes no flow (`--plan` with no `--watch` still enters triage). The flow records no `owner`, `tab` or `agent`, so no wake line goes into the shell of the user. Every change of `flow.json` holds the flow lock (`flow.lock`, see `file_lock`), because the conductor, its decision models and the commands of the chat write it at the same time. |
| `flow watch --flow ID` | The watcher of a flow in a terminal ("The Terminal Flow"): it prints the questions, takes the typed replies, shows the progress and ends with the final report, which it marks as reported (`mark-reported --flow`). It takes the watcher lease at once from a chat or from another terminal; one line names a live watcher that it replaces. A `pending` flow gets the triage question, when its queue has none yet. A flow that ended takes no lease: the command prints the final report again. `Ctrl+C` ends the watch only, and the flow goes on. Its output is text; only an error is JSON. Exit code: 0 for a done flow, for `Ctrl+C` and for a takeover; 1 for a stopped flow, a refused epic and an error |
| `flow kind --flow ID --kind simple\|complex [--reason T]` | Record the triage result of a `pending` flow, once: the kind and its first stage (`plan` or `design`), logged as a flow note. Prints `flow`, `kind` and `stage`. For both kinds, it writes the record `conductor.json` first and then starts the conductor ("The Conductor", "The SIMPLE Stages"); it also prints `conductor` (`flow`, `by`, `method`, `pid`, `log`). A launch that fails is no `error`: `conductor` has `error`, the flow log has a note and the watchdog starts the conductor. A second call is an `error`, except for a flow that has the same kind but no record `conductor.json` (the first call stopped between the two writes): it starts the conductor now. `complex` is an `error` with the item `epic_runner` when the runner has no design step; the flow stays `pending` ("The Gate for New Work"). `plan`, `plan-review`, `design create`, `design review`, `run`, `resume`, `design start` and `design worktree` refuse a `pending` flow. |
| `flow conduct --flow ID [--by flow-kind\|flow-start\|watchdog\|user\|requeue\|end-pass\|flow-resume\|flow-rebuild]` | The conductor of a flow (Story 4). `flow kind` and `flow start --kind simple\|complex` start it detached through `conductlaunch` (output in `<flow folder>/conductor/conductor.log`). A simple flow goes to `conductsimple` (Story 15, "The SIMPLE Stages"): the plan or the check of the given plan file, the explanation, the implement question, the run and the publish, which ends the flow. For a complex flow it runs the design stage with no subagent and no chat: the design session, its prompts, `design check`, a `design-format` decision for a not-ready epic, `epic-explain.md`, the design-review question and `design start` on a yes. Then it runs the story stages in the same process (Story 11): the worktree, the plan session and the run of each ready story ("The Story Stages"). The end stages follow (Story 12): the publish, the CI wait and the merge of each story, then the pull request of the epic and the end of the flow ("The End Stages"). It then ends when each story is `done`, `failed` or `blocked` with no merge conflict. Its record is `conductor.json` in the flow folder. A second conductor of the flow prints `conductor: busy` and exits; a pending or quiet flow, or a record that is `done` or `stopped`, prints `conductor: idle`. A flow that is due opens again before these checks ("How an ended flow opens again"). Only `--by requeue` waits for a live conductor to end. `--by end-pass` only ends a flow whose conductor the watchdog gave up ("The end pass"). It prints one JSON line at its end (`done`, `stopped` or `quiet`). |
| `flow pause --flow ID [--by WHO] [--reason T]` | Needs CLI 1.3.0. Hold an `active` flow with no loss of work ("Pause and Resume a Flow"). The flow becomes `pausing` at once. It becomes `paused` when no runner session and no Git command of it is left. `--by` (default `user`) names the author. Each other state is an `error`, and nothing is written. Returns `flow`, `sessions` (the result of each pause request), `state` and `next`. |
| `flow resume --flow ID` | Needs CLI 1.3.0. Continue a `paused` or `stopped` flow, only when the owner asks ("Pause and Resume a Flow"). A refusal is an `error`, and it writes nothing. Returns `flow`, `state`, `conductor` (`started`, `not started` with `error`, `running` or `none`), `resumed_sessions`, `refused_sessions`, `changed_worktrees`, `refused_changes`, `stopped_side_tasks` and `next`. |
| `flow stop --flow ID [--after-task] [--by user\|agent] [--reason T]` | Stop a whole flow. The flow becomes `stopping` at once, and every runner launch of it is refused (the check sits in the one place that starts a runner, `start_session`, and in `design start` and `design worktree`). `design start` and `design worktree` check again while they hold `git.lock`, and `design start` checks once more before its push; the flow does not become `stopped` while a command holds that lock. A launch checks again and registers its supervisor under the flow lock, so a stop either sees the session or the launch starts nothing. The supervisor records its pid and then checks the flow again before it starts the runner, so this also holds when the launcher was interrupted. Without `--after-task`: cancel every open question (a `question wait` gets `cancelled`), stop every live session with the v1 `stop`, mark the active claims `stopped`. With `--after-task`: send the v1 `stop --after-task` to every live session and keep the questions and claims, so the questions that a runner needs to reach the task boundary can still get an answer. A claim ends (`stopped`, its open questions `cancelled`) when no live session of the flow is left; the flow becomes `stopped` when no active claim, no live session, no holder of `git.lock` and no `pr-create` of a killed publish or of a killed create of the final request is left (`flow next` and `flow status` check it; a pause waits in the same way). Returns `sessions` (each stop result with its `step`), `cancelled`, `stopped_claims` and `state`. `halt.models` of `flow.json` lists the decision model and report model sessions that it stops: a decision model gets its retry, and a report model gets none. In both forms, a `starting` or `running` side task becomes `stopped` ("Side Work"), at the latest before the flow becomes `stopped`; the command does not stop the subagent, and the result file stays readable. No question of a `stopping` or `stopped` flow takes its recommendation by itself. The one exception is a session question after `--after-task` (`flows.takes_auto`). It is then the head of the queue, also behind an older question that has no answer (`flows.queue_of`; `flow status`, `flow list` and `question list` use this order). The conductor stays while a live runner waits on such a question, and starts its timer when no chat watches. `flow stop` writes `stopping` under the queue lock. A `stopped` flow is an `error`. |
| `flow done --flow ID` | Make a flow `done` by hand ("The Done State"), for example one that ended with no publish. A report model that runs stops first. Refused: a flow with another live session or an unanswered question, a flow whose report model cannot stop, and a `pausing`, `paused`, `stopping` or `stopped` flow. A `done` flow stays `done`. After the end, the driver removes the merged work of the flow ("The Clean-up of a Whole Flow"). Returns `flow`, `state` and `next`. |
| `flow cleanup --flow ID [--no-host]` | The clean-up of a whole flow by hand ("The Clean-up of a Whole Flow"), for a SIMPLE and for a COMPLEX flow. The driver starts the same clean-up itself, before the final request opens and at each end of the flow. `--no-host` makes no call of the Git host, so it removes only work that needs none: the last end pass uses it. The command asks `gh` or `glab` for the state of the recorded final request. Before the merge, only `done` stories, `done` side tasks and older runs go. After the merge, the epic or the run goes too. A closed request, or one that nobody can read, removes nothing. Each removal needs a merge proof and a creation record, as in "Clean-up of Merged Work". A COMPLEX flow gives `pr`, `state` (`open`, `merged`, `closed`, `unread`, `no-host` or `null`), `done`, and one result for each part that was left: `epic`, `stories`, `side`, `runs`. A SIMPLE flow gives the result of its current run (`removed`, `done`, `worktree`, `branch`, `kept`) with `pr` and `state`. `side` has the `done` side tasks, and `runs` the older runs. When such a flow has no run worktree or no recorded request, or its host cannot be read, the command prints `run_error` beside them with exit code 0, and with none of them it is an `error`. With the publish choice `push` or `off`, the run stays as the result of the flow (`code: deliverable`, `done: true`). A paused or stopped flow, a flow that opens again and a flow that another flow took over ("Take Over an Epic") are an `error`. A flow that changes during the clean-up keeps the rest: the output has the reason in `refused`. The watchdog runs the same command for a `done` flow when a later merge can come ("The Later Merge") |
| `flow rebuild --flow ID [--epic epic/<slug>] [--base B] [--take-over]` | Bring a lost flow back. A `flow.json` that is there stays as it is (`source: state`); only a rebuild that is not finished goes on (last sentences). Else the state mirror restores it first (`source: mirror`). Else a COMPLEX flow is written again from its branches (`source: branches`), see "A Lost State Folder and Mirror" in `recovery.md`. With `--take-over`, a new flow takes the integration branch of a paused or stopped flow ("Take Over an Epic"). It returns `epic`, `base`, `worktree`, `design`, `took_over`, `request`, `steps` (story → state), `ready` and `notes`. It is an `error`: no epic branch with the owner mark of the flow (and no `--epic`), a branch of another flow that the takeover does not accept, no commit of its own that adds the design, a base that is not certain, not a local branch or an `epic/` branch, the epic branch or a story branch checked out in the main checkout, a host that cannot be read, a create of the final request that still runs, no remote or no `gh`/`glab` login. It writes nothing then. From the branches it writes `flow.json` and the conductor record (state `running`, stage `stories`): a `done` story gets the stage `ended`, a `running` or `planning` story the stage `worktree` and its `plan_file`, a `queued` story no record. A story whose `design merge` by hand did not end, or stopped on a conflict, gets the stage `merge`. A started story with no worktree gets a folder that nothing uses. Then it starts the conductor (`--by flow-rebuild`, result `conductor`). A rebuilt story has no `plan_session`. A committed plan that is gone from its worktree is no plan of the story, but its ticked boxes make the story `running`. This is also true for a plan that a staged rename moved out of the plans folder, or to a new name that is gone. The committed ticks also count for a plan with an uncommitted edit, for example one that removes the ticked boxes. So before a run, the conductor checks its plan (usable, and no ticked work with no commit) and starts no new plan session for a `running` story or for a `planning` story with a usable plan. A plan with no open box runs with `--review`. A resume of that run drops the flag when the plan has open tasks again. A `running` story that fails a check asks `run-start`. A `planning` story with no usable plan gets the normal plan stage. After a stop, run the same command again. For an `active` rebuilt flow it writes a missing record, gives a started story with no worktree (or with the main checkout) its path and starts the conductor when the record is not final, no conductor lives and no other flow has its branches. `flow resume` writes a missing record of a rebuilt flow in the same way. |
| `flow status --flow ID` | What a new chat needs to carry on. It only reads the state, but it starts the end pass of a flow whose conductor the watchdog gave up ("The end pass"), and it posts the missing facts to the message bus ("The Message Bus"). Its fields: `kind`, `stage`, `state` (`active`, `stopping`, `stopped`, `done`), `result` (`complete` or `incomplete` for a `done` flow, else null; "The Done State"), `accepted_design` (`path`, `blob`, `by`, `qid`), `task`, `repo`, `base_branch`, `owner`, `state_root`, `design` (`path`, `file`, `title`), `epic` (after `design start`: `branch`, `worktree`, `base`, `remote`, `pr`), `claims` (`worker`: the label, `driver` for the conductor; `stage`, `state` = `active`, `released` or `stopped`, `claimed_iso`; no `step`), `active_claims`, `steps` (state, `blocked_by`, `reason`, `plan`, `session`, `pr`, `branch`, `worktree`, `published_sha`, `merged_sha`, `conflicts`, `saved_conflict`, `worktree_removed`), `run` (the run worktree of `run --new-worktree`) and `publish` (the pull request of a SIMPLE flow), `ready`, `side` (each side task by `id`, with `state`, `work`, `route`, times and `stale`; no brief and no result text; `[]` with no task; "Side Work") and the flow's `sessions` (with their `step`). Each active claim has `activity`: `waiting for you: <qid>` or `working`. A claim counts as waiting only when it has an open question and its lease file shows `holding: true`, `command: "question wait"` and a `t` newer than the watch gap (3 min): an open question alone does not prove a wait (`waiting.py`). The claim `driver` of the conductor holds no such lease, so it shows `working` and `question_open: <qid>` while one of its questions is open. `waiting_for_you` lists the waiting claims and sessions; a session whose prompt is bound to an open question has `waiting_for_you: <qid>`. `epic_stage` (null before the epic gate starts) gives the stage `final checks` of the epic: `stage`, `news` (the last news line: `final checks`, `base merged into the epic branch`, `conflict corrected`, `checks corrected`, `ready to merge`, `waiting for the host` or `explanation of the changes`), `ready`, `reason` (fixed words and ids) and `since`. An unknown flow is an `error`. |
| `flow next --flow ID [--timeout S] [--json]` | The orchestrator chat's watch call for the whole flow. It holds the flow watcher lease (`flows/<flow>/watcher.json`; a newer `flow next` takes it over, the older prints `a newer watch took over`, reports nothing and moves no cursor; when a terminal took it, one more line names the terminal and the command that takes the flow back, but not with `--json`: "The Terminal Flow"; the lock `watcher.lock` covers the takeover, the owner record and the report), makes the watching chat the flow's owner, records its wake targets ("The Wake Targets") and records its account (`chat_account`, see "The Account Record"; during the wait only a new login in the same folders), starts the watchdog when none runs ("The Idle Wake-up"), runs the stored account switch at each poll, and blocks until: a new head question (the oldest open one); a head whose plan or draft changed (`CHANGED`, one time for each revision); the head again with `replay: true` and its existing deadline for a new chat (another chat id; without chat ids, a watch more than 3 min after the last one; after a terminal watch, each chat); the reminder time of a shown head (`reminder: true`, once); a question that the queue answered by `auto` or made `stale`; an important event of any flow session, or routine events that waited 30 minutes ("Grouped Updates"); a story state change (`Story 3: UserService: queued → planning`; a story that appears `queued` does not count); a flow state change (`FLOW stopping → stopped`; `FLOW opened again: ...` for a `done` flow that opened again); the state `done` (it returns at once, with the last news, one `FLOW done` line and no `next:` line: "The Done State"); a `done` or `stopped` flow whose `REPORT` line the chat did not get ("The Report Line"); a new flow decision line `by auto` with the reason `decide = 0` (the queue answered the implement question at once: the update line `⏩ <text> (decide = 0)`, once for each line, counted in the flow cursor) or with `trivial: true` (the conductor logged a trivial prompt of a design session or of a story plan session that a decision model answered: `⏩ <question> → <answer> (trivial: <why>)`, counted in the same cursor); a switch of the chat account (`switches`: the `ACCOUNT CHANGED` block; its first report gives the open head again with `REPLAY`); a new flow decision line of a restore from the state mirror or of `flow rebuild` (the update line `♻ <text>`, once for each line, counted in the flow cursor); a change request that is recorded, applied or refused (one update line for each, counted in the flow cursor: "Change Requests"); a news line of the epic gate (the update line `◆ ready to merge: <request>`, once for each line, counted in the flow cursor as `epic_stages`: "The epic step"); a side task that ended (the line `SIDE s1 ended · ...`, once for each task, counted in the flow cursor as `side`: "Side Work"; a `running` task with a new id adds the line `SIDE s1 started · the watch goes on`, which ends no wait); a `lost` session (its supervisor exited; not one that an account switch moves, or that it stopped and could not start again); the claim `driver` when it renewed no lease for the watch gap (3 min; `lapsed`: a dead conductor, which the watchdog starts again); a limit with a known reset for which the chat armed no wake-up (`wake_to_arm`, "The Wake Record"; news once for each reset); the wake time of the flow (`wake_due`); or `S` seconds (default 6900). A call that started after the wake time also takes the wake-up. Each problem is reported once per chat; a new chat hears about the open ones again. Every session's update lines continue after the chat's cursor of that session (`seen.json`), carry a tag (`[Story 3: UserService · run]`, or `[plan]` without a story) and go to `flows/<flow>/to-post.json` for the Stop hook; the flow cursor is `flows/<flow>/seen.json`. The cursors move after the report is printed. A return for the timeout keeps the routine lines back. Prints short text: the flow line (kind, stage, the epic title, the flow state when it is not `active`, stories done and active, open questions), the `FLOW` line, the update block (see below), `LOST` and `QUIET WORKER` lines (each names `flow recover --flow ID`; `QUIET WORKER driver` is a dead conductor), the `SIDE` lines (fixed text and the id; a new chat hears the line of each `running` and each `ended` task again), `WAKE` (the wake time came: it names `flow wake --flow ID --fire`), `LIMIT` (the exact `flow wake --flow ID --at TIME` command; it stays in each report until the chat runs it; it is the same for a near and a far reset, and it asks nothing), then the question (`QUESTION <qid> (from <sender>, <story>, <kind>)` with the marks `REPLAY`, `REPOST`, `NOT SHOWN` and `CHANGED`, its timer, the `show:` and `notify:` lines, the `reply:` command (`question answer --reply`), the `answer:` and `more time:` commands, details), the `REPORT` line of an end (one time for each end) and `NO NEWS` on a timeout. The update block is one text block for the chat: a marker line (`----- update lines to post (post this block as is in the last message and add no sentences of your own; a question stays last) -----`), a fenced `text` block, and the marker line `----- end of update lines -----`. The block holds, in this order, the `ACCOUNT CHANGED` block (the two accounts, the stage and the stories; for each session its outcome, the step of the user and the `resume` command), the update lines (also their `Plan:` and `Done:` lines), the story change lines (`Story 3: UserService: planning → running`), and the `•`, `⏩` and `⏱` lines of the closed questions (a question that `decide = 0` answered shows as `⏩ <question> → <answer> (decide = 0)` instead of `⏱`). The fence is longer than each run of backticks in the lines. The action lines are outside the block, as plain text, in their old order: the flow line, `FLOW ...`, `!`, `LOST`, `QUIET WORKER`, `SIDE`, `WAKE`, `LIMIT`, the question lines, `REPORT`, `FLOW done`, `NO NEWS` and `next:`. The text ends with the `next:` line and then the plain-text form of the question between two marker lines, so the form is the last block. The chat posts the block as it is and adds no sentences of its own, and the question stays last. `--json` has no block: its fields stay as they are. `REPOST` is the reminder of a shown head with no reply: once, at its reminder time, or, for a policy key with no reminder, when a third of its wait is left (a built-in default; a question with no timer has none). `NOT SHOWN` marks a head that an earlier `flow next` gave to the chat, but that has no `shown` time: show it, then run `question shown`. `CHANGED` marks a head whose plan or draft changed after the user saw it: its text has a new explanation, and `flow next` reports each revision one time. The flow line names `waiting for you: <qid> (worker <label>)` for each waiting claim ("`flow status`"), also on `NO NEWS`. An update line of a waiting story or session adds ` · waiting for you: <qid>` to its tag. `--json` prints `state`, `flow_state`, `epic`, `steps` (the `title` of each story), `updates`, `question`, `closed`, `steps_changed`, `switches`, `lost`, `lapsed`, `side` (`id` and `state`, `ended` or `running`), `wake_due` (`at_iso`, `reset_iso`), `wake_to_arm` (`at`, `at_iso`, `reset`, `reset_iso`, `tool`, `long`: always false), `report_line` (the text of the `REPORT` line, or null), `stories`, `open_questions`, `waiting_for_you` and `heartbeat`. |
| `flow recover --flow ID [--json]` | What continues the flow after a kill; it reads the state and changes nothing, with three exceptions: a decision model whose job names a gone plugin path gets a new `job.md` and starts again ("The Decision Model", "A job of 2.2.1"), a flow whose conductor the watchdog gave up goes on to its end ("The end pass"), and each `blocked` item that needs a step of the user gets its question ("The Question of a Blocked Item"). As each command with `--flow`, it also posts the missing facts to the message bus ("The Message Bus"). Each item has one `action`: `finish-op` (a kill stopped an operation: the same command again), `watch` (a live session that nothing watches: the chat attaches with `AP next <session> --catch-up`), `resume` (a lost or failed session), `blocked` (the user must do a step first: `why` is the `exact resume lost: <reason>` text, or names a journal that cannot be read, a session that the user stopped or a lost session whose inbox holds a stop request (a `resume` would lose that stop), `user_step` the step) or `continue` (the chat runs the command of the next stage, `run here`: for example the triage of a `pending` flow, or `AP flow conduct --flow ID` for a lost conductor). A flow that its conductor runs (`conductrec.owns`: a record that is not `done` or `stopped`, also a lost or `refused` conductor) gets no item for its stories, only `why` (one exception: a lost session that waits for a step of the user gives its `blocked` item): `its conductor runs it` (a live conductor), or `its conductor stopped` for a `refused` record, which names `conductor.log` and `AP flow conduct`. `flow next`, `flow status` and `status` also start the end pass of such a flow. A flow that is due (`flowreopen.due`), also a `done` one, gives one `continue` item for the flow, `AP flow conduct --flow ID`, and no item for a story or another part ("How an ended flow opens again"). A lost conductor (a `running` or `waiting` record and no live process: `conductrec.restart_due`) gives one `continue` item for the flow: `AP flow conduct --flow ID` (the chat runs it in the background; the watchdog may start it first, "The Watchdog", and a second start is harmless). So `flow recover` reports a lost session and a dead conductor, and starts neither. Only the items of the chat stay: no chat worker runs a part, so an item has no worker, brief or restart count. A simple or complex flow with work and no conductor (autopilot 2.1.0 started it, 2.2.1 started it with the steps of the driver off, or a CLI older than 1.3.0 rebuilt it) gets no item either, only `why`: `no conductor runs it`, with the order to tell the user. The chat does the triage of a `pending` flow itself (`continue`). After an account switch the chat gets one more `finish-op` (`flow next --flow ID --timeout 0`) while a session must still move or the `account-switch` journal is open; the part of such a session gets no item of its own. A session that cannot move gives `blocked`, and one that did not start again gives `resume` with the reason. A kill in the question queue gives one `finish-op`: any queue call delivers the stored answers. A `flow wake` that a kill stopped gives the chat one `finish-op` (`flow wake --flow ID --at TIME`); the work of the flow goes on beside it. Each lost decision model (kind `decide`) gives the chat one `resume` item (`AP resume <session>`); one that ended gives none, and so does one that this command started again. A decision model is no session of a story part. The first that fits counts, in this order: an open journal, a live session, a lost or stopped session. A `failed` or `stopped` run of a simple flow that is published already ends the flow: it gets no `resume`. Prints short text; `--json` prints `items` (`action`, `step`, `story`, `stage`, `why`, `command`, `folder`, `session`, and for a `blocked` item `question`: the id of its question) and `why` (why there is no item: the flow is stopped, done or finished, nothing is lost, its conductor runs it, or no conductor runs it). A `stopping` flow gives only `watch` items. A side task gives one item at most, after the wake item and before the decision items, with fixed text and ids ("Side Work"): an `ended` task, or a `running` task whose result file is settled, that is not `done` gives the action `side` (`AP side show --flow ID --id S`; the chat tells the user, then runs `AP side done`); a `running` task past `side.STALE_S` gives a `blocked` item (the chat checks the subagent with its host and asks the user whether to start the task again or to close it with `AP side done --result-file FILE`). A `starting`, `stopped` or `done` task, a stopped flow and a done flow give none. The command still writes nothing for them, and such a `blocked` item gets no question. |
| `flow list [--repo PATH] [--active]` | The flows of a repository, from the main checkout or any linked worktree (the common Git folder, `git_dir` in `flow.json`), newest first; outside a repository every flow. Each: `flow`, `kind`, `stage`, `state`, `task`, `repo`, `owner`, `created_iso`, `active` and `why_active` (active claims, open questions, live sessions, stories left in `queued`, `planning`, `running` or `merging`; a `done` flow is never active), `watched`, `between_watches`, `open_questions`, `head`, `stories`, `sessions` and `next` (`flow next --flow ID`). `--active` lists only the active ones. |
| `status [--flow ID]...` | Needs CLI 1.4.0. The status of flows as Markdown text, not JSON: for each flow a first line, the table of the stories, the side task lines, the diagram and its Note ("The Status of All Stories" in `monitoring.md`). With no `--flow`: each flow of this repository that is not `done`, also a `paused` or `stopped` one, the newest first (outside a repository: of each repository, as `flow list` does); with no such flow it prints `There is no open flow.` A flow that survives only in the state mirror counts too. With `--flow`, which can repeat: each named flow, also a `done` one; an unknown id is an `error`. With more than one flow, a heading with the flow id is above each block. It uses no model and calls no host. It starts the end pass of a printed flow whose conductor the watchdog gave up ("The end pass"), and a lost record comes back from the mirror. With `--flow`, it also posts the missing facts of each named flow to the message bus ("The Message Bus"). It makes no other record change. |
| `bus [--here] [--flow ID] [--from ADDRESS] [--kind message\|direct\|fact\|overlap] [--search TEXT] [--limit N] [--follow]` | Needs CLI 1.5.0. The owner reads the message bus ("The Message Bus"): the last 30 messages of all repositories as text, the oldest first, one line for each. `--limit` gives another number (0: no limit). `--here` takes the channel of this repository only (an `error` outside a repository). `--flow` takes the messages of a flow and to it, `--from` those of one author (`owner` or `<flow>/<story>`). `--search` finds a part of the text, the branch, the request, the commit or a file name, in upper or lower case. An end fact also shows its branch, request, commit and 10 file names at most, the names of the search first. `--follow` then prints each new message until `Ctrl+C`. A read first posts the facts that a kill lost |
| `bus who [--here]` | Needs CLI 1.5.0. One block for each live story of all repositories: its address, stage, branch and changed files. A story of a held flow that still counts as live has a mark (`paused`, `pausing` or `stopping`). The flow record is the truth: no ended or stopped story shows, and none whose flow is not in this state folder. It first starts the end pass of a shown flow whose conductor the watchdog gave up ("The end pass") |
| `bus say [--to ADDRESS] TEXT` | Needs CLI 1.5.0. The owner posts a message to the channel of the current repository, or a direct message to one address. An address is `<flow>/<part>`: a story id, `simple`, `design`, `epic`, `flow` or a side task `s<N>`. A direct message goes to the channel of the address (the channel of the flow, and for a `worktree` side task the one of its repository), so the command works in each folder. A side task that did not start (`starting`, or `stopped` with no `ran`) gets none: a failed start gives its id to the next task. Prints one JSON line: `message` (its id), `to` and, for an ended story, `ended` (`result`, `branch`, `request`) with a `note`. The command takes one text: write `--` before a text that starts with `-`. The command refuses when `AUTOPILOT_AGENT` is set, and when its input or its output is no terminal: so an agent and the chat of the owner cannot post with it. A refusal, an unknown address, a text with a secret (only its class shows) and a problem of the bus are an `error` with exit code 1 |
| `flow publish-choice --flow ID [--mode pr\|push\|off] [--draft]` | Record what the user chose in the chat for the publish of a single run (`flow.json` key `publish_choice`, default mode `pr`). `publish` of a run of this flow without a story uses it when it has no `--mode`, and adds `--draft` from it. A story publish ignores it. A new choice replaces the old one. |
| `flow wake --flow ID --at TIME [--reason T]` | Record the time at which the chat of a limited flow must wake ("The Wake Record"). `TIME` is the limit reset plus 2 minutes, as epoch seconds or ISO text (a time with no zone is local time). The command is journaled. The same time again changes nothing (`changed: false`); a record that the watchdog armed with this time becomes the chat's (`by: chat`). Another time replaces the record. It writes one decision of kind `wake` for each armed wake-up and starts the watchdog when none runs. A `stopping`, `stopped` or `done` flow is refused. Prints `changed`, `pending`, `at`, `at_iso` (local time with its zone), `reset`, `reason`, `cli` and `session`. The command arms no wake tool of the host: the chat does that. |
| `flow wake --flow ID --fire [--json]` | The wake-up came. First the account check, as at the start of `flow next` (the chat becomes the owner, its account is recorded, the stored switch runs). Then the quota probe with the `cli` and the `session` of the wake record. **Limited:** the wake-up moves to the new reset plus 2 minutes (15 min from now when the probe gives no reset time), and the output names the time for the wake tool of the host. **Free, or no answer:** the record is fired, and the output is the `flow recover` plan, with the same three exceptions (the repair of a 2.2.1 decision, the end pass and the questions of the `blocked` items). Each fire writes one decision of kind `wake` with `fired` and `waited_min`. A fire of a record that has fired, was cancelled or does not exist, and a fire on a `stopping`, `stopped` or `done` flow, writes nothing (except those three) and prints the plan. `--json` prints `fired`, `why` (why nothing fired), `quota` (`status`, `cli`, `resets_at`, `source`, `error`), `limited` (`tool`, `at_iso`, `reset_iso`, `long`: always false), `account_changed` and `recover`. |
| `question add --flow ID --from LABEL --question T [--option O...] [--kind question\|choice\|yesno\|draft] [--recommend N\|--recommend-text T] --reason T --decision KEY [--details-file F] [--session SID --prompt PID] [--approve-design FILE]` | The conductor, a decision model or the chat sends a critical question to the flow's queue (`<state>/flows/<flow>/questions/q<N>.json`); the orchestrator shows it to the user. Prints the question with `qid` (`<flow>.q<N>`), `position`, `head`, `recommended` and `never_expires`. With `--session` and `--prompt` the question is bound to that open prompt of a session of the flow (in a held flow, also to the prompt that a pause kept): it takes the prompt's kind and options (yes/no: `yes`, `no`; draft: `accept`, `revise`, `edited`, `reject`). A bound design draft with format problems gives its `problems_file` as the details file when `--details-file` is missing; an explicit `--details-file` wins. Without them the kind is `--kind`, else `choice` with options, else `question` (free text). `choice`, `yesno` and `draft` need a recommendation; a `question` without one never takes an answer by itself, but it has an end ("The last deadline of a question" in "The Retry Limits"). A draft recommends `--recommend 2 --recommend-text "revision text"` for revise; `edited` is never a recommendation. A recommendation the answer flags cannot send is an `error`. `--decision` is a policy key (its response time and reminder). The question records its `story` (`Story 3: UserService`): the story of its session; a question with no bound session has no story. `--approve-design FILE` makes the design-review question of a complex flow: a yes/no question that records the file's path and Git blob hash (`design_review`); a yes (by the user, the agent or `auto`) stores them as the flow's `accepted_design`, and the answer shows `accepted`. The driver writes the explanation of the epic for this question (`epic-explain.md`), and it is the details file when `--details-file` is missing or not found. The design-review question and each draft question store `explain`: the `source` file, its Git blob hash (`blob`) and the explanation (`file`). See "The Explanation of a Question". A `done` flow becomes `active` again, so the question is shown. With `[timeouts] decide = 0` (also `0s`, `now`), a `--decision decide` question with a recommendation is not asked: `add` answers it at once (`state: answered`, `by: auto`, reason `decide = 0`), at any place in the queue. A `pausing` or `paused` flow keeps it open, and the first queue call after `flow resume` answers it. If a kill stops `add` after it saved the question, the next queue call answers it before it shows a head. Without a recommendation the question waits. |
| `question shown QID` | The orchestrator showed the head question to the user: its timer starts now (the `--decision` timeout and reminder; `remind_at` is stored). Only the head (the oldest open question) can be shown, one question at a time; the timer of a head that is not shown does not run while a chat watches the flow. Each question also has a last deadline, which needs no shown question ("The last deadline of a question" in "The Retry Limits"). When no chat watches it (no live `flow next`, and no watch ended in the watch gap), the conductor starts the timer of the head at each pass (`qnudge.unwatched`, `shown_by: driver`) and sends one driver notification of it (then `driver_notified`, only when the desktop notification or the wake line of the chat went through; a conductor that stopped between the mark and the notice, or a notice that failed both ways, sends it on its next pass), so the flow goes on with no chat; a head with no recommendation gets the mark and the notification too, with no `deadline`: the conductor ends it. A driver timer is no show to the user: `flow next` reports such a head again as `NOT SHOWN`, and an agent answer to a critical one gets the warning. A second `shown` keeps the deadline (`already_shown`) and removes the `shown_by` mark. It returns `text`: the final plain-text form that the chat shows as the last part of its message ("Showing a Question" in `hosts.md`). For a question about an epic, a plan or a draft, the text starts with the full explanation, also in a second `shown`. A source that changed gets a new explanation first, and the driver keeps the source that the user sees now ("The Explanation of a Question"). `--notify` also sends one driver notification (one line of the question and the clock time of the default; `notified` holds the status of `AP notify`), also for a question shown before (a `REPOST` or a `REPLAY`). `--nudge` starts a detached timer process, with no model call, so a host with no completion notice wakes: it types the wake line `autopilot: question <qid> waits: run AP flow next --flow <id>` into the owner tab at the reminder time and at the deadline (at the deadline it first runs the queue sweep, so the recommendation is taken even when the chat is idle), or sends it with `orca agent send` to an Orca chat, or sends a desktop notification ("The Wake Targets"). One nudge runs for each question and timer (`nudges/<qid>.json` with a lock); `nudge` is `started`, `running`, `failed` (the process did not start; the form is still shown) or `none`. The nudge ends when the question is no longer open; `question extend` moves its times. |
| `question answer QID (--choice N \| --action accept\|revise\|edited\|reject \| --text T \| --reply TEXT) [--text T] [--text-file F] [--by user\|agent] [--reason T]` | Answer an open question (any position). `--reply TEXT` reads the free reply of the user: a number, an option text, or a word (a draft's `accept`, `revise: <text>`, `edited`, `reject`; `yes`, `no`; `recommended` or `default`; `wait` or `more time`, 30 minutes more through `extend`; `never` or `no auto-answer`). `--by` defaults to `user` with `--reply`, else it is required. A free-text question (kind `question`, kind `text`, or a `choice` with the `Other` option) takes any text. Any other reply is refused: the output is `{"understood": false, "reason": ..., "text": <the form again>}` and the exit code is 2. An answer `--by agent` to a critical question (each draft, and the keys `triage`, `design`, `decide`, `limit` and `recovery`) that was never shown still goes through, but the output has a `warning`, and a decision-log line (kind `note`) keeps the `--reason`. No reason text removes this warning. `--action revise` takes the revision text in `--text`. A `choice` by its number keeps the `--text` that comes with it (`Revise the plan`: what must change). A session question goes to its prompt through the same rules as `answer` (`sent: true`); when the session waits on another prompt or none, the question becomes `stale` and nothing is sent. When the session is lost, the question keeps the answer until the resumed runner asks again (`state: open`, `sent: false`, `kept_answer`; see "The Question of a Lost Session"). Answers of questions without a session are logged in the flow's `decisions.jsonl`; the supervisor logs the others when it sends them (with `qid`). The answer goes through its journal `flows/<flow>/ops/answer-<qid>.json`: after a kill, the next queue call (`question answer`, `list`, `poll`, the deadline sweep) delivers the stored answer, and the first answer wins. The same command again reports the answer and sends nothing; another answer to an answered question is an error. |
| `question wait QID [--timeout S]` | Block until the answer: returns at `answered`, `stale` or `cancelled` (`flow stop`), or `open` after `S` seconds (default 540, below the 10-minute command limit of Claude Code). |
| `question extend QID (--by 30m \| --never)` | More time from now (a question that is not shown yet gets this time when it is shown), or no auto-answer. The question does not end before this time, and with `--never` it has no end at all. `extend SESSION` on a prompt that this question holds does the same. |
| `question list --flow ID` | Every question of the flow, oldest first, with `head` and `open`, `open_block` (the short "Open question" block of the head: question, numbered options, recommendation, clock time of the default; the chat ends every reply with it while a head is open) and `default_in_s` for each question (seconds until the recommendation is taken; null when it never is). Every queue call first checks the queue: an open session question whose prompt is gone becomes `stale`, a kept answer whose prompt is open again is sent, and a shown head past its deadline takes its recommendation (`by auto`, `waited_min` since `shown`, logged). |
| `probe host-lifetime [--report] [--stop]` | A check of what survives the end of a chat. It is a check only: no other command reads its result and it blocks no code. Without a flag it starts three dummy processes that write a heartbeat every 10 s for up to 24 h: `inherited` (detached start, host variables kept), `clean` (detached start, clean environment) and `job` (the user job, started as the supervisor is). It writes `<state>/probes/host-lifetime.json` and prints the three pids and the next step. End the chat (for example in Orca: switch the profile), then `--report` prints, per dummy: `method`, `pid`, `alive`, seconds since the last beat, the `host_vars` the dummy saw and `survived` (the pid is alive, its command line still names the probe, and its beat is fresh). A pid that belongs to another program shows `pid reused`, and an unreadable command line shows `identity unknown`: neither is signalled. The report also says whether the chat is the same chat (`same_chat`). `--stop` ends the dummies and releases the job. |
| `account [--json]` | Print the account of this environment: `claude_config_dir`, `codex_home`, `orca_profile` (each a path or `default`), `account_id` (a short hash of the Claude account, or `unknown`) and the `label` (the Orca profile id, else `claude_config_dir`). It reads only `CLAUDE_CONFIG_DIR`, `CODEX_HOME` and the account uuid of the Claude folder; the output holds no token, key, email or other value of the environment. `--json` is accepted: the output is always JSON. See "The Account Record" below and `limits.md`. |
| `quota-probe [--cli claude\|codex] [--session ID]` | Is the account of this environment `free`, or `limited` until a reset time? Three steps in order, and a step with no answer goes on to the next: (1) the newest open limit episode of a session with the same account (`--session` reads that session only; an episode with no `account` or no reset time gives no answer): a future reset gives `limited`, a past one `free`, no process starts; (2) the CLI's own rate-limit record on disk, no call and no process (Claude: `rate_limit_info` in the transcripts; Codex: `rate_limits` of the `token_count` events in the rollouts); (3) Claude only: one cheap `claude -p` call (smallest model, low effort, no tools, no saved session, no MCP server, no hook, a fixed prompt, a timeout), at most once in 10 minutes for one account (cache: `<state>/quota/<key>.json`; a cached `free` can hide a limit younger than 10 minutes that has no episode and no disk record). `--cli` defaults to the executor of the repository config, else `claude`. Prints `ok`, `status` (`free` or `limited`), `resets_at`, `resets`, `resets_in_s`, `source` (`limit-episode`, `disk-record` or `model-call`), `model_call`, `account` (the record and its `label`), `cli`, `notes` (why a step gave no answer, never a raw reply) and, for step 3, `cached` and `checked_at`. With no answer (also Codex after steps 1 and 2): `ok` false, `error`, exit code 1. It never raises and never reads a credential file. |
| `_supervise SDIR [--env-file F] [--launch-method M] [--launch-label L]` | Hidden: the supervisor process, started by `plan`, `plan-review`, `design create`, `design review`, `run`, `resume` and a decision model (`decide.start`); never call it by hand. `--env-file` is the clean environment of a service-manager start: the supervisor loads and deletes the file and starts itself again with it (`os.execve`, same pid; POSIX only). A start whose file is gone ends the manager job and exits 0 without a run. `--launch-method` (`launchd`, `launchctl-submit`, `systemd-run`, `job-breakaway`, `popen`) and `--launch-label` say how the launcher started it; the supervisor records them in `session.json` under `launch` with `host_vars` and `kept_account_vars`. The start result of `plan`, `plan-review`, `run` and `resume` has the same method as `launch_method`. |
| `layout [--create]` | The docs layout: `folders` (`designs` = `docs/designs`, `designs_completed` = `docs/designs/completed`, `plans` = the effective `plans_dir`, `completed`, `backlog` = `docs/backlog`, `architecture`; `designs_completed` and `architecture` are `optional`: never `missing`), `files` (`CLAUDE.md`, `AGENTS.md`, the backlog `README.md`), `context_files` (`CLAUDE.md`, `AGENTS.md`, `docs/architecture/*.md` that exist), `missing` and `problems` (a plans folder that holds `docs/designs`). `--create` makes the missing folders (`.gitkeep` in empty ones) and a backlog `README.md` navigation skeleton, and lists them in `created`. It never makes an optional folder and never makes the designs folder inside the plans folder. |
| `backlog add --title T --slug S --worth yes\|no\|later --priority P1\|P2\|P3 --finding-key K [--where path:line] --evidence-file F --criterion TEXT... [--related TEXT] [--flow ID] [--step ID]` | Write one item `docs/backlog/<YYYYMMDD>-<slug>.md` (no commit): front matter (`worth`, `added`, optional `where`, `finding_key`, `priority`), the title, `## Evidence` (the file F), `## Acceptance criteria` (one checkbox per `--criterion`), `## Related work`. Adds a link line under the heading of its `worth` in `docs/backlog/README.md` (makes the heading or the file when missing, keeps all other text, never adds a second line for a file). An item with the same `finding_key` in this checkout, or in the flow with `--flow`, is returned (`created: false`) and nothing is written. With `--flow` the check and the write hold the flow lock, and the flow record (`flows/<flow>/backlog.json`) keeps the full item, its step and `state` (`pending`, `written`, `merged`); in the base checkout of the flow (`repo` in `flow.json`) an item is refused when the epic or run worktree exists (the error names it), and before that it waits in `flows/<flow>/backlog/` (`pending: true`, no README change), except in a SIMPLE flow that already runs in that checkout (`backlog.md`); when the step of the first copy failed, was queued again or lost its file, the stored item is written here (`recovered: true`) and the record moves to this step. In a step worktree of a complex flow (`--step`, or the worktree or branch of a step in `flow.json`) the README stays as it is (`readme: skipped ...`): `design merge` updates it. In the epic worktree the README stays too: `design publish` updates it. A bad `worth` or `priority`, an empty field or a file name that another item uses is an `error`. |
| `backlog list [--flow ID]` | The items of `docs/backlog` (`yes`, then `later`, then `no`; oldest first), or of the flow record with `--flow` (with `exists`: the file is still in its worktree, or in the flow folder while it is `pending`). |
| `decide start --flow ID --event KIND --text-file F [--story N] [--session SID] [--prompt P] [--file PATH] [--pr URL] [--timeout S]` | Debug: start a decision model for one event of the flow (`decide.start`, Story 10). The event text comes from the file and goes into the job file and `event.txt` only. The start is routed like a flow start ("Routing of a Decision Model"): a repository with a router calls agrouter, and a failed call starts the host default and sends one `⚠` line. Prints one JSON line: `decision` (the id `<flow>.d<N>`), `session`, `state`, `outcome`, `problem` and `driver_question` (a start can settle at once, for example `no-cli`). A quiet flow (stopping, stopped or done) gets no model: `decision` null and a `note`. A wrong event kind, a missing subject key or a file that cannot be read gives one JSON error line and exit code 1. |
| `decide wait ID [--timeout S]` | Debug: call `decide.advance` about every 2 s until the decision is `settled`, its lost record has an end (`closed` or `unrecovered`: "A Lost Decision Record") or the time ends (default 240 s). Prints the record with the `session` of the newest start and `timed_out`. A `lost` record holds the `fix` (`AP resume <session>`). |
| `decide show ID` | Debug: print the record of the decision (`decisions/<id>/decision.json`) with the `session` of its newest start. It changes nothing. |
| `change add --flow ID [--step N] (--text T \| --text-file F)` | Ask for a change of a story, or with no `--step` of each story that is not merged (Story 13). A simple flow has one story with the id `simple`: each change is for it, with or without `--step simple`. It appends the first line of the change to `flows/<flow>/changes.jsonl`; the conductor applies it at the next safe point. Prints one JSON line with no text: `change` (the id `<flow>.c<N>`), `id`, `flow`, `story`, `target` (`story` or `flow`), `state`, `task`, `reason`, `t` and `stories`. A merged story gives `state: refused` with the reason `story-merged` (also a simple flow that is done), and a flow that is stopping, stopped or done gives `flow-stopping` (exit code 0). One JSON error line, exit code 1 and no write for: a flow with no kind yet or with no conductor at work, an unknown story (`unknown-story`), an empty text, a text over 4000 characters, a text with a secret or the name of a secret key, and a file that cannot be read. |
| `change list --flow ID` | The changes of the flow, oldest first, as `change add` prints them (no text). `state` is `recorded`, `applying`, `applied` or `refused`; `stories` has the state, the task and the reason of each target story. |
| `change show ID` | One change `<flow>.c<N>` with its `text`. It changes nothing. |
| `side start --flow ID --brief-file FILE --host claude\|codex [--worktree [--repo PATH] [--base REF] \| --dir PATH]` | Record a side task and make its work place ("Side Work"). The chat calls it before it starts the background subagent for work that the user asks for beside the flow. The brief comes from the file, never from the command line. A brief that is empty, over 20,000 characters, has a NUL character, a secret or the name of a secret key is refused and nothing is stored. The task has no work place by default. `--worktree` makes a sibling worktree on the new branch `side/<flow>-<id>` (from `--base`, else the base branch of the flow; with `--repo`, from `HEAD` of that repository). `--dir` names an existing folder and never makes or removes one. `--repo` and `--base` need `--worktree`, and `--worktree` and `--dir` exclude each other. A flow that is `pending`, stopping, stopped or done takes no task. Prints `flow`, `id`, `state`, `work` (`kind`, `path`, `repo`, `base`, `base_sha`, `branch`), `route` (`host`, `model`, `effort`, `source`: fixed words, "Routing, Views and Recovery"), `started`, `result_file` (the absolute path that the subagent writes as its last act), `brief_file`, `stale` and, for a task with no work place, `checkout` (the fixed line that tells the brief to change no file of the repository of the flow). |
| `side show --flow ID --id S` | Print the result of a task: `text` (cut at 4000 characters, with `cut: true`), `result_size`, `result_file` and `secret`. A result that holds a secret or the name of a secret key prints no text (`secret: true` and a `note`). It is the only side command that prints text of the user. A task with no result file, or with a file that changed less than 5 seconds ago, is refused. |
| `side done --flow ID --id S [--result-file FILE]` | Close a task after the chat gave its result to the user. From `ended` or `stopped`. A `running` task needs `--result-file`: the final message of a subagent that could not write the result file (a secret in it is refused). A second call prints `already: true`. It keeps the worktree. It compares the status of the checkout of the flow with the one of `start`; a change adds the fixed line `warning`, and `done` is never blocked by it. |
| `side list --flow ID` | The tasks of the flow, oldest first, with fixed fields only (`id`, `state`, `work`, `route`, `started`, `ended`, `done`, `result_size`, `secret`, `checkout_changed`, `cleaned`, `worktree_removed`, `result_file`, `stale`) and no text. It moves a `running` task with a settled result file to `ended` first. |
| `side clean --flow ID --id S` | Remove the worktree and the branches of a `done` task of kind `worktree`, under the Git lock of the flow, only with a proof that the work is merged ("Clean-up of Merged Work"). A task that is not `done` is an `error`. A task of kind `none` or `dir` prints `nothing to remove` and is never touched. A refusal is no error: the output holds `kept` (the reasons) and the same command runs again after the cause is fixed. Prints `removed`, `done`, `worktree`, `branch`, `remote_branch` and `local_branch` (`deleted`, `gone` or `kept`) and `kept`. |
| `plan-review PLAN [--flow ID] [--max-restarts N] [-- CLI ARGS]` | Start the runner's review of an existing plan file (`--plan-review PLAN`): no planner questions, no drafts, no branch. Relayed like a `plan` session. New work passes the gate first (see "The Gate for New Work"). Refuses to start when the runner has no plan review. |
| `run --plan PATH [--new-worktree] [--worktree-path DIR] [--branch NAME] [--flow ID] [--step N] [--max-restarts N] [-- CLI ARGS]` | Start plan execution; new work passes the gate first (see "The Gate for New Work"). Default restarts: `run_retries` of `[limits]` (5). Reuse the flow id of the plan and of earlier runs. `--new-worktree` makes `<parent>/workspaces/<repo>/<Summary>` (the plan title, else the branch with a capital first letter) with `git worktree add` or reuses the branch's existing worktree, copies and commits an uncommitted plan and repository configs there, and runs inside it. With `--flow`, every file changed, created or deleted since the flow started (its first session keeps a `baseline` of the files that had changes before) moves too: it is committed there in one "add plan and flow changes" commit, and this checkout gets it back as in HEAD. A file that had changes before the flow is copied but kept here. A file that another open flow of this checkout recorded stays here, with no copy ("The Files of Another Flow"). No move or commit takes `.ralphex/progress/` or `.ralphex/worktrees/`, also with no `.ralphex/.gitignore`. The same commit holds the `pending` backlog items of the flow with their README lines. When `docs/backlog/README.md` stays for another flow, the commit also holds the README lines of the items that this flow wrote in this checkout. `flow.json` records the worktree as `run` (`path`, `branch`, `base`). The run session logs both lists as autopilot decisions. The flow log gets one note for each operation: it names the `moved` and `kept` files, and the `stayed` files with their flow (`left`). The session keeps `source_repo`, so this folder's chat, `list` and the hooks still find it. A runner `--worktree` flag is turned into `--new-worktree`. Refuses a place `place` marks unusable. `--branch` names the run branch (the runner's `--branch`). Refuses a plan that git ignores: the plans folder must not be in `.gitignore`, because the run commits the plan. `--step N` (with `--flow`) runs a story of the design: start it in the story worktree (`design worktree`), with a story in `planning` or `running`; it refuses `--new-worktree`. The session keeps `step` and `design`, and the story becomes `running` with its `session` and `plan`; the output adds `step`. A story run is a journaled operation (`run-step`: `flows/<flow>/ops/run-step-<sid>.json`; steps `reserve`, `launch`, `mark-running`). After a stop, run the same command again: it starts one runner with the reserved session id and records `running` once (`resumed: true`). When the stopped or failed launch made no session (no `session.json`), another plan or other runner flags replace its journal. A launch that is refused and makes no session leaves no journal. After the journal is gone, the same command reports the active session that it started (`op_id` in `session.json`). `--new-worktree` is a journaled operation too (`new-worktree`, see Kill Safety). After a stop, run the same command again: it continues also when the plan has already left this checkout (`resumed: true`). A moved file that changed after its copy stays in this checkout, and the output names it in `restore_problems`. Another `--branch` or `--worktree-path` is an `error` while the first run is unfinished. A child `git worktree add` of the stopped run that still runs is waited for, up to 300 s; after that the command is an `error`: run it again when that pid has ended. |
| `next SESSION [--timeout S] [--catch-up] [--json]` | The chat's watch call. `--catch-up` (reattach) also returns an open prompt an earlier watch reported. Blocks until a prompt the chat has not seen, a notable event, the end, or `S` seconds (default 6900, under the 2 h background limit). Continues after the last reported event on its own. Prints short text (see "The `next` Report"); the update lines are one block between two marker lines, as in `flow next`; `--json` prints the `wait` report. The owner chat runs the stored account switch at each poll; only the chat of a session with no flow also records its account, once at the start. While a switch moves the session, nothing of it is reported (status `switching` at the timeout). After the move it prints `ACCOUNT CHANGED` and the `next` command of the new session (`account_changed` in `--json`). A prompt of a queue session shows its safety answer time (`safety answer at HH:MM`, which `question add` replaces). While a queue question holds the prompt, it shows `in the question queue` and no time; with `runtime = never` it shows `no timer of its own`. A prompt with no safe answer at its deadline and no queue question shows `still needs input` in place of a time; the supervisor then reads no queue for it, and only a later `recommend` answers it. A prompt that a queue question holds never shows it. |
| `wait SESSION [--since SEQ] [--timeout S] [--any]` | The full JSON report, for diagnosis and tests. Blocks like `next` or until `S` seconds pass (default 240). `--any` also returns on phase changes. |
| `answer SESSION ... [--prompt ID] [--text-file F] [--by user\|agent] [--reason TEXT]` | Answer the prompt the session waits on (see below). `--prompt` names the id of the prompt the answer is for: another open prompt refuses it, and the `answer:` line of `next` carries it. After a response time answered a prompt of the session (`auto_closed` in `state.json`), `answer`, `recommend` and `extend` need `--prompt`, so a late reply never answers the next prompt. `--text-file` reads the text from a file, so `$`, quotes and backticks reach the runner unchanged. A missing or unreadable file gives one JSON `error` line with the path and exit code 1, and sends nothing; `recommend` and `question answer` do the same. |
| `recommend SESSION <answer flags> --reason TEXT [--prompt ID]` | Register the answer to send when nobody replies before the prompt's deadline (policy in `response-times.md`). |
| `extend SESSION (--by 30m \| --never) [--prompt ID]` | More time for the open prompt, or no auto-answer for it. On a prompt that a queue question holds, it moves the timer of that question (as `question extend`), and it refuses when that question is already answered. |
| `ask-timer start\|wait\|cancel\|extend --id ID [--decision KEY] [--seconds 1h] [--max S] [--by 30m] [--never] [--text T] [--nudge]` | Timers for agent-level questions; `wait` returns `reminder`, `pending` (chunk over), `expired`, `cancelled` or `never`. `start --text` stores the full form that the chat showed; the `reminder` result returns it as `text`, so the chat shows the whole form again ("Reminders of runner prompts" in `hosts.md`). The `reminder` event of `next` for a standalone runner prompt carries its form as `text` the same way, and the `next` text prints it after a reminder line. `start --nudge` (a host with no completion notice) starts a detached process, with no model call, that types `autopilot: timer <id> reminder\|expired: run AP ask-timer wait --id <id>` into the tab of the chat at the reminder time and at the deadline, or sends a desktop notification without a tab; `nudge` in the result is `started`, `running` or `failed`. |
| `notify --text T [--title T]` | `AP notify` sends one desktop notification (`osascript` on macOS, `notify-send` on Linux). Prints `{"sent": true\|false, "status": "sent\|no-tool\|failed"}`. The exit code is 0 when sent and 1 when not (`no-tool`: no `osascript`, no `notify-send`, or Windows; `failed`: the command exited with a non-zero code or could not start), so the chat knows to use the push tool of its host. The title and the text go to the tool as data, never as script source. Use it for each shown question that is not in the queue, and for each reminder of a runner prompt. |
| `policy` | Effective response-time policy after the config file and `AUTOPILOT_TIMEOUTS`. A `decide` timeout of 0 (`0`, `0s`, `now`) means: do not ask the implement question. `report` lists such a decision in `without_user`, not in `timeouts`. |
| `log (SESSION \| --flow ID) --kind decision\|recovery\|fix\|note --text TEXT [--reason TEXT] [--by user\|agent\|auto] [--question TEXT] [--waited MIN]` | Append an agent decision to the session's `decisions.jsonl`, or with `--flow` to the flow's (`flows/<flow>/decisions.jsonl`: flow-level decisions such as the triage, the epic and the story order; the flow needs `flow.json`). `--by auto` marks a choice taken on a timeout without a reply; add the question and the minutes waited. It also marks a `decide = 0` decision: give the exact `--reason "decide = 0"` and no `--waited` (`flow next` and `report` match this text). |
| `timer SECONDS` | Sleep, for timing agent-level questions. |
| `stop SESSION --after-task \| --cancel [--by user\|agent] [--reason TEXT]` | Stop once the current task is done and committed (in a review phase: when the review round ends), or cancel that. Ticked boxes alone do not end a task: the stop waits for the task's commit, or for the runner's next section header. Events `stop-queued`, `stop-cancelled`, then `stopped` with `after`. When the runner stops with every box of a task ticked in the working copy but not in the plan at `HEAD`, `stopped` also has `uncommitted: true`, `files` (the changed files) and `tasks`, and its line says to commit or discard the changes before `resume`. |
| `resume SESSION [--by watchdog]` | Start a stopped, failed or lost session again, a run or a plan: the same runner arguments and response times (no new choice), the same folder and flow. The arguments and the configs of now give the executor and its command (see "The Session Resume"). The runner continues from the first open task. A session that still runs is an `error`: stop it first. It stops the runner that a lost supervisor left behind first (see "Children That Outlive a Kill"). For a run it refuses (an error that starts with `exact resume lost:` and names the task, the files and the directory) while a task has all boxes ticked in the working copy of the plan but not committed, because the runner skips a ticked task: commit the changes, or discard only the listed files, then run `resume` again. The two commands of the error leave out files that had changes before the flow and untracked repository configs; the error names them. A refused `resume` starts nothing; the log of the old session gets each `exact resume lost:` line once. It checks the ticked work again after it stops the old runner. A folder that is gone is refused the same way. A launch that is refused (another live session for the target) leaves no journal. After the new session starts, a lost old session gets the status `stopped`, so no later `resume` of it restores its state. Returns the new session. Its `session.json` has `restore_from`, the session that it resumes: the supervisor takes the state of a lost one over. An open queue question of a lost session moves to the new one with the same `qid`, timer and shown state (`rebound` lists them; see "The Question of a Lost Session"). It is a journaled operation (`resume`: `sessions/<old id>/ops/resume.json`; steps `stop-orphan`, `carry`, `decision-head`, `launch`, `rebind`, `record-step`). After a stop, run the same command again: it starts one runner (`resumed: true`). A second `resume` of a session reports the active or finished (`done`) session that resumed it already, also through a resume of that resume and through every branch of resumes (an active one comes before a finished one); when there is neither and the newest one is lost, it is an `error` that names it. When the flow lock is busy at `record-step`, the output has `step_error`, the journal stays and the same command records the story; a story that has a newer session by then keeps it. The new session keeps the extra metadata of the old one (`step`, `design`, `context` and other v2 keys; not the worktree that the first start made), and a story records the new session (`step` in the output). A story run (also `run --step`) holds `git.lock` while it starts, so it waits for a running `design merge`; a `done` story starts no run. The driver always refuses to resume a report model (kind `report`). A decision model (kind `decide`) keeps the argv, `executor` and `runner_command` of the old `session.json`; a missing program is an `error`, and no ralphex runner replaces it. Its resume does no check of ticked work and no `record-step`, and its orphan check takes the job file as the target. The driver refuses this resume when nobody would read the result: the decision ended, was abandoned or started a newer model, or its record is lost ("A Lost Decision Record"). It also refuses it while an old question of the model is open. `--by watchdog` is for the watchdog only ("The Watchdog"): the command does not wait for another `resume` of the session, the new session has `restart_by: watchdog` in its `session.json`, and a busy lock, a decision record that cannot be read now, a child that still runs or a `step_error` gives exit code 75 (`busy` or `step_error` in the output): try again later. |
| `wait SESSION --catch-up` | JSON form of `next --catch-up`. Start after the last event any wait reported (`seen.json`), reading the full timeline (`events.jsonl`) when it is older than the last 40 events. Every wait holds the run's watcher lease (`watcher.json`, with the chat id); a newer wait takes it over and the older returns `{"superseded": true}`. |
| `watch-status [SESSION]` | Per run: `alive`, `status` (`lost` when the supervisor died), `watched`, `owner`, `seen`, `seq`, `unseen_updates`, `reported`, `step`, `worker` and `worker_watched` (a live lease of a claim), `flow_watch`, `last_write`, `limit`, the four fields of a lost session ("The `wait` Report") and, for a resumed session, `resumed_from` (the old `session` and its `last_write`). For a session of a flow with `flow.json` (`flow_watch: true`) only the flow watcher lease of `flow next` counts as `watched` (the lease of a claim never does), and `owner` is the flow's owner. Without SESSION: the repository's live runs, its ended, unreported ones, and its lost ones that need a resume. |
| `mark-reported (SESSION \| --flow ID [--group])` | The final report was posted: the hooks and the chat wake cron stop asking for it. `--flow` marks every session of the flow, also of a run with no `flow.json`, and writes the time (`reported`) in `flow.json`, also for a flow with no session. `--flow` with `--group` (CLI 1.4.0) marks each flow that the last `report --group` of this flow showed in full, when the flow still has the same end. The output has `marked` and `not_marked`: a flow of `not_marked` opened again or ended again after the report, so its new end gives its own line. With no saved group report, the command is an `error`: run the report first. A flow whose lock stays held is an `error` too, after each other flow got its mark: run the command again. |
| `hook prompt\|stop\|session-start` | Plugin hook entry (stdin: hook input JSON). See `control.md`. The hooks also look up the flows of the checkout (`flow list`, any worktree of the repository): a flow that still runs, has unseen session updates or a lost session, and that no `flow next` watches, is described once (its sessions are not described one by one). A `done` flow is not described. Each lost session that needs a resume is named with its last write, its open limit and the command that continues it: `resume SESSION`, in a flow `flow recover --flow ID`. A live session that resumed another one names it. The Stop hook blocks the flow owner's turn with `start flow next --flow ID in the background`, and checks the update lines of `flow next` (`flows/<flow>/to-post.json`: every line of the update block, not only the update lines) as it checks those of `next`. It checks the layout too: each line must be in the last message and inside a fenced code block of it (a message may hold more than one block). A line that is missing, or present but outside a block, stops the turn once; the check clears the list first, so it never blocks in a loop. A line outside a block gets its own reason: post the lines again in one `text` block, as the last message, with no tool call after it. A new chat finds a flow in triage or design before any runner session exists. On `session-start` and `prompt` (never `stop`) the hook also records the account of the chat for each flow and each session with no flow that the chat owns, in any repository (`chat_account`, "The Account Record"): a light scan of the 20 newest flows and the 40 newest sessions, a write only when the record changed, and an error gives no output. When that account changed, the hook adds an `ACCOUNT CHANGED` line with the command that moves the work, until `flow next` (or `next` of a session with no flow) reports the switch. For work of another chat that no chat watches, it only compares the account and offers that command. The hook moves nothing. |
| (supervisor) | Records the owner's terminal tab (`tab` in `session.json`). Unwatched for 10 min with news (for a flow session no routine event is news), it sends the wake line to the chat ("The Wake Targets"), every 20 min; after the end it lingers up to 6 h until reported. A session of a `done` flow sends no line and does not linger. Event `wake` (`how`, `why`). For a session of a flow with `flow.json` only the flow watcher lease counts, the targets are the flow's (`flow.json`, which `flow next` updates for a new chat), the line is `autopilot: reattach to flow <flow> (<why> in run <session>): run flow next --flow <flow>, then post the missed updates`, and one wake line serves all sessions of the flow (`flows/<flow>/woke.json`, every 20 min); the event adds `flow`. After an idle line of the watchdog, it sends none for an ended run ("The Idle Wake-up"). |
| `report [SESSION] [--flow ID] [--text \| --group]` | The final report. `--text` prints the complete text of the report of one flow, as Markdown and with no model start (it shows the saved text of "The Report Model"), in the layout of `report.md` ("The Terminal Flow" has its parts). `--group` prints the same text for each flow of the repository that ran in the same time, also through a third flow: the oldest one first, with a line `---` between two reports. A flow that still runs is only named in one line, and a flow whose records cannot make a report gets one short line. Both forms are of CLI 1.4.0. They need `--flow` and no session, they bring lost records back, and only the named flow gets the look of "The end pass": a group report starts nothing for another flow. They do not mark a flow as reported. After the print, `--group` saves the end of each flow that it showed in full, for `mark-reported --group` ("The Report Line"). With none of the two options, the command prints JSON: every session of a flow (with `alive`: true while its work goes on, executor, `models_used` call counts, `steps`: each step's section, model and `how`, and `router_log`: every selection in agrouter's log during the session, matched to its step by time, the report's only source for models and efforts), the merged decision log, `timeouts` (every choice taken without a reply: question, chosen, `waited_min`, `recommended` false when the driver fell back to the first option or a blind accept, reason; `decide = 0` decisions are not timeouts), `without_user` (every decision the user did not make: by `auto`, `agent`, `autopilot`, `agrouter` or `ralphex`, notes, account switches and wake-ups left out), `waits` (the waits for a usage limit, one for each armed wake-up of the flow: `reason`, `armed`, `fired`, `waited_min`; `fired` and `waited_min` are null for one that did not fire; a wake time that the chat armed again after the watchdog is one wait, from the first arm), `switches` (each account switch once: `switch`, `t`, `old`, `new`, `stage`, `story`, and the newest outcome of each session), `decision_starts` (one row for each start of a decision model, oldest first, from `decideroute.start_rows`: `time`, `decision`, `event`, `story`, `session`, `host`, `model`, `effort`, `source` (`agrouter`, `default`, `config` or `rule`), `reason`, `reused`; a `model` or `effort` that agrouter did not choose is the text `host default`; the start of the report model is one row with `event` `report-explanation` and `decision` and `story` null; empty with no model), `explanation` (`{text, commit, corrections}` of the report model, or null; "The Report Model"), and the branch's commits and diffstat: input for the final report. `git.commit_count` and `git.changes` (the diffstat line) come from the record `report_git` of `flow.json`, which the driver saves before a merge or a clean-up can erase them (`reportgit`); both are null when nobody knows them, and a flow with no epic branch and no run has none of the two. `side` has one row for each side task of the flow (`[]` with none): fixed fields only, no brief and no result text ("Side Work"). `no_external_review` has `{session, story, reason}` for each run session with no external review (`[]` with none; `story` is null for a run of no story; CLI 1.4.0). `limits` has one row for each effective retry limit (`key`, `value`, `source`). The route of a side task is also in `subagents`, with `role` `side-<id>` and `type` `side`. `checks` has one row for each CI check of a published commit whose wait ended, for each story and for the final request (`story` `epic`): `story`, `pr`, `name`, `state` (`passed`, `failed`, `skipped`, `permitted`: it failed and its project permits that, `unavailable`: no runner took it or it was cancelled, `unfinished`) and `required`. The report also has `result`, `pull_request`, `no_request`, `problems`, `owner_actions`, `conflicts`, `ci_retries`, `checks_unread` and `required_left` (`reportfacts`; "The Final Report" in `report.md`). `cleanup` has one row for each branch of the flow with its worktree: is it removed, and why it stays. In a `done` or stopped flow, each branch that stays, except the expected final work, is also in `problems` (class `cleanup`) and in `owner_actions` ("The Clean-up in the Report"). In a `stopping` or `stopped` flow, the action of each open problem row is `when the flow is stopped, continue it: AP flow resume --flow <flow>`: the flow takes no other command. For a flow that another flow took over, the action names that flow. The missing approvals stay, and a flow that ended `incomplete` keeps its requeue command. |
| `stop SESSION` | Interrupt the CLI gracefully, then kill its process tree. It signals a recorded pid only when its start token is still the recorded one. A lost session gets the status `stopped`: no `resume` restores its state, and its open question becomes stale. It holds `move.lock` of the session, so neither the watchdog nor an account switch resumes a session that the user stops; it waits up to 15 minutes while one of them holds that lock, and a move that does not end in time is an error. When one of them moved the session, or a batch of change requests resumed it (`restart_by: changes` in `session.json`), it stops the newest one: `session` in the output names it, and the status `stop queued` says that its supervisor has not registered yet. |
| `watchdog status` | The watchdog of this state folder. It reads only: `running`, `pid`, `started`, `last_check`, `last_work`, `sessions` (each session that the last check did not leave alone: `action` and `reason`; also each conductor under the key `conductor <flow>`: `restarted`, `retry`, `refused`, `error`, or `skip` while it is live; also each flow that waits for its clean-up under `clean-up <flow>`: `wait`, `clean-up` or `error`), `job` (`python`, `driver`, `version` = always `2.2.1` for a job of the CLI, `cli` = the version of the CLI, `method` = `launchd`, `systemd`, `schtasks` or `detached`, and `refused`: why there is no job), `start_error` (the last start that failed; null after a start that worked), `state_root` and `log`. See "The Watchdog". |
| `watchdog stop` | Remove the user job of the watchdog and end the watchdog: `stopped` and `pid`. The supervisors continue. The next session start, `flow start` or `flow next` can start the watchdog again; the `note` in the output says so. |
| `watchdog run [--once] [--root DIR]` | Hidden: the watchdog process, started by its job or by `watchdog ensure`; never call it by hand. `--once` makes one check and ends. `--root` is the state folder. Prints `ended`: `no work`, `one check` or `another watchdog runs`. |
| `watchdog move SESSION` | Hidden: the watchdog runs it as a child; never call it by hand. One pass of the account switch that concerns the session ("The Account Switch"). Prints `switch` (null: there is none), `busy`, `sessions` and `settled`. |
| `watchdog ensure` | Hidden: a session start, `flow start` and `flow next` run it as a detached process; never call it by hand. It starts the watchdog of this CLI version or a newer one, unless one runs (`watchdog`: the method, or `it runs already`). It tries a second time with no job when the first start gives no watchdog. |
| `list [--all]` | Sessions of this repository (`--all`: every repository). An entry of a plan session with a mode has the field `mode` (`review`, `design` or `design-review`); the start result of `plan-review`, `design create` and `design review` has it too. |
| `config-set FILE KEY [--section S] (--value V \| --value-stdin) [--private]` | Set one INI key, uncommenting a template line when one exists. `--private` makes the file 0600 and its directory 0700. Use `--value-stdin` for secrets. In a file inside a Git repository it refuses a secret (`api_key`, tokens, passwords, `notify_webhook_urls`, an `--api-key` argument) and every `notify_*` key, also with an empty value. Refuses a line break in the key, section or value. |
| `config-set ... --comment TEXT` | Also write full-line `# TEXT` comments right above the key (once). |
| `config-init [DEST] [--tool ralphex\|agrouter\|autopilot] [--force]` | Write the tool's full commented default config to `.ralphex/config` (runner: only `config`, not `agents/` or `prompts/`), `.agrouter/config` (router: its embedded defaults, made in a temporary config directory with no key) or `.autopilot/config` (the response times, the decision model and the retry limits, with their defaults). Keeps an existing file; `--merge` upgrades a partial (hand-written) one to the template with its current values and comments, backing up the old file in the state directory (file mode 0600, folder 0700). `--merge` refuses a repository file that holds a secret or a `notify_*` key, and names the keys only. `doctor.repo_configs` shows each file as `missing`, `partial` or `full`. |
| `install-wrapper --docs F... --doc-dirs D... [--windows] [--force]` | Install the Codex-through-router wrapper into `.ralphex/scripts/` and print the `codex_command` value. The first line of a generated wrapper holds the marker `autopilot-wrapper v2`. |
| `upgrade-wrapper` | Write an older generated Codex wrapper again with the current template. It reads the doc lists from the old wrapper, keeps the `.cmd` and `.py` pair form, and rewrites `codex_command` only when the path changes. A hand-written wrapper and a current wrapper stay untouched, and the command says so. Run it from the repository root. `doctor` reports an old wrapper in `setup_incomplete` and puts a hand-written wrapper that does not forward all arguments in `warnings`. |
| `config-show FILE` | Active INI lines with secret values shown as `<set>`, also an `--api-key` argument. `doctor` shows its effective settings the same way. |
| `plan-rev snapshot\|diff\|supersede PLAN [--by NEW]` | Revisions of a finished plan: snapshot before a change; diff against the last snapshot (with task counts, `checked_boxes_lost` and the check verdict); supersede an old plan by a re-planned one (backup kept, `git rm` when committed). See `plan-revision.md`. |
| `publish RUN_SESSION [--mode pr\|push\|off] [--base B] [--title T] [--body-file F] [--draft] [--step N]` | Push the run branch (from its worktree when it has one; never forced) and open a pull request with `gh` (GitHub) or `glab` (GitLab), or reuse an open one. The open request of the branch is looked up first on both hosts (`gh pr list --head`, `glab mr list --source-branch`; a request from a fork does not count). A lookup that fails is an `error` and opens no request. The request that is opened or reused is recorded at once in `requests[<branch>]` of `flow.json`. By hand, for a story and for a run with no flow, only an open request counts, so this command can open a new request after a closed or merged one. The final request of a SIMPLE flow (a run with no story) follows the rules of "The Final Pull Request" also by hand, with its guarded create, its base and its proof: `proof_problem` says why the request has no proof. Before this request, and after an end by hand, the driver removes the merged work of the flow ("The Clean-up of a Whole Flow"). The conductor follows stricter rules for a story too ("The publish and its request"). Every `gh` and `glab` request command names the repository of the pushed remote (`--repo`: the push URL of Git, with `insteadOf`, `pushurl` and `pushInsteadOf` applied and an SSH host alias resolved with the user and the port of the URL (an `ssh://` URL percent-decoded first, as Git does) (brackets of a short URL, `[addr]:path` or `[host:port]:path`, read as Git does; an IPv6 address goes back into brackets in the repository URL) by the SSH command of Git: `GIT_SSH_COMMAND`, `core.sshCommand`, `GIT_SSH`, else `ssh`), never the default repository of the tool. Messages and logs show a remote URL without user, password, token and query. The host name of that URL selects `gh` or `glab`, never the project path. Base (a SIMPLE flow: "The Final Pull Request"): the branch the run started from (`start_branch`); for a run on a feature branch, the branch it was created from (reflog); the default branch when that base is not on the remote. A new request is ready when the run is `done`, or when it is `stopped` and the facts show that it finished; otherwise it is a draft, and `--draft` forces a draft. A `stopped` run is ready when the plan has no open box, every ticked task has its commit, no tracked file in the run folder is changed (untracked files do not count), and the reviews finished or were skipped. The plan is also looked up in `completed/` next to it (run folder first, then the repo). In each place the same name with the other date prefix (`YYYY-MM-DD` or `YYYYMMDD`) comes next, so an active renamed plan wins over an old archived copy. The runner reads the boxes: a box in a code block or after the last task does not count. Runners before v1.7.0-windows.6 read a plan differently: a code fence only at an indent of up to 3 spaces; a `##` line, and a `#` line after the title, ends a task also with no space after the marks; an open box whose text shows `[ ]` or `[x]` does not keep its task open. A box that these older rules or the current rules show open counts as open. `resume` uses both rule sets too when it looks for ticked tasks without a commit. A run folder that does not have the run branch checked out (the runner removes its own worktree with `use_worktree = true`) cannot be checked, so it gives a draft, as does a plan or a work tree that cannot be read. The reviews count as finished when the run has a `finalizing` section, or the runner archived the plan into `completed/` of the run folder, or `output.log` has the whole line `all phases completed successfully` after its last section header. The section and the line count only in the last attempt of the runner (after a restart, the reviews run again). They count as skipped when the runner argv holds `--tasks-only` or `-t`. A `review-skipped` event alone is not enough. A publish pushes by commit id, so a commit made during the publish stays local. A `stopped` run also gives a draft when its branch gets a new commit, or its folder checks out another branch, during these checks. A run that is `failed` or `running` is a draft. Every failed check is one reason; the reasons go in a "Draft because:" section of the pull request body (also with `--body-file`) and in the output field `draft_reasons`. That field is the decision for this run (empty when the run is ready), not the state of a reused request: `pr.draft` gives the state, and it is true only for a draft. Only a story publish marks a reused draft ready, and no publish turns a ready request into a draft. This command never changes the body of an existing request ("The list of problems in the request" names the one part that the end of a flow writes). Before the push it writes the `pending` backlog items of a SIMPLE flow into the run folder, and it commits the flow's uncommitted backlog files on the run branch in one `docs(backlog): add N item(s)` commit: the files of the flow record for that folder, every backlog file in a worktree of the run, and in place only the files that were not dirty when the flow started. Returns `branch`, `folder`, `base`, `base_why`, `commits`, `uncommitted` (without the two runner folders), `backlog` (`files`, `commit`, `message`, `error` when the commit failed; null when there was nothing to commit), `pushed`, `pr` (`url`, `created`, `draft`), `draft_reasons` (mode `pr` with commits to publish), `skipped` with the reason (also the draft reasons when it opens a new draft), and logs the outcome. In a SIMPLE flow it also records the request in `flow.json` (`publish`: `pr`, `branch`, `base`, `remote`, `session`) for `flow cleanup`, and the publish of a `done` run makes the flow `done` (`flow_done`, "The Done State"). The conductor ends the flow itself after its publish (`flow_done: false`). The record has `draft: true` when this publish wants a draft. Mode is `pr` unless the user asks for `push` or `off` in the chat. The title is the plan title (`Add the user service`); `--title` only for a title the user names. A story run (`step` in its session, or `--step N`) is a story publish: the base is always the integration branch `epic/<slug>` of `flow.json` (another `--base` and `--mode push\|off` are refused), the publish fails when that branch is not on the remote (no fallback to the default branch), and an open request of the head branch is reused only when it goes into that branch (another base is an error). It goes to the remote that `design start` recorded. One publish of a story runs at a time (`publish-<step>.lock` in the flow folder), and `design merge` waits for it. A `done` story is not published again. A `--body-file` that cannot be read is an `error` before any change. The publish journal keeps `--title`, `--draft` and the text of `--body-file`: a rerun of a stopped publish without these flags uses them. Before its push, a story publish removes the stored `pr` until the pull request step ends, so a publish that fails or stops there leaves the story not mergeable. When the push URL differs from the fetch URL, the branch check needs Git 2.31 or newer (`GIT_CONFIG_COUNT`, so the URL is not in the command line of that check). It adds `step` and `published_sha` (the step branch commit that this publish pushed) and records `pr`, `published_sha`, `session`, `published_session`, `published_status` (the run status at that publish) and `published_ready` in the story state. `published_ready` holds `sha` (the pushed commit) and `reasons` (the draft reasons of this publish, also `--draft`; empty when the commit is ready). `design merge` reads it for a stopped story. With no request tool for the host (no `gh` or `glab`) it records `pr_skipped: no-tool` in place of `pr`; the next push removes it. A reused draft of a story becomes ready when there is no draft reason (see above) and `--draft` is not set. A publish of a run with no story adds the reason `a newer run of the flow started: its commits are not checked` when a newer run of the simple flow exists at that time: the request is a draft. The reasons are stored in the journal at the first run of a tip, so a rerun keeps the same decision and `result_id`; a new branch tip, another run session or another end of the run decides again. A rerun looks up a stored pull request again, also after a stop at the end of the publish, and records what it finds: a replacement request, or no `pr` when none is open (then it says to publish again). A story publish that gets no pull request (another base, or the request was not created) removes the stored `pr`, so `design merge` refuses the story until a publish succeeds. The publish is a journaled operation (`publish`: `flows/<flow>/ops/publish-<sid>.json` for a story, else `sessions/<id>/ops/publish.json`; steps `backlog`, `prepare`, `push`, `record-push`, `pull-request`, `record`). After a stop, run the same command again: it continues at the first open step, and it pushes, opens a request and logs its outcome only once (`resumed: true`). When the branch tip changed after the stop (it is not the tip before or after the backlog commit), it logs what the stopped publish did and starts again. A rerun after the journal is gone (a stop after its end, before the output) logs nothing again, and it reports the open request as reused (`created: false`) and `backlog: null`. A child `gh pr create` of the stopped run that still runs is waited for, up to 300 s; after that the publish is an `error`: run it again when that pid has ended. |
| `place [--plan PLAN] [--flow ID] [--branch NAME] [--summary TEXT]` | Where the implementation run should work: `checkout` (`main checkout` or `worktree`), `branch`, `default_branch`, `dirty` (without the plan and the two runner folders), `operation`, `use_worktree`, `recommended` (`worktree`, `here` or null), `why`, and `options` (recommended first, each with `run_args` for `run`, `usable`, `reason`, `text`; the worktree option also has its `path`). `run` refuses a place that is not usable (for example a new worktree from a feature branch), unless `--force`. With `--flow`, the worktree option also lists `moves` (files changed during the flow: they go to the new worktree) and `keeps` (files with earlier changes: copied, kept here). A file that another open flow recorded is in no list ("The Files of Another Flow"). `names`: the proposed `branch` and `path`, after the fixed convention `{type}/{slug}` (`{type}` = `feature` or `bugfix`) and the folder `<parent>/workspaces/<repo>/<plan title>`; `--branch` (a name the user asked for) wins over the convention; the options' `run_args` carry `--branch` and `--worktree-path` when they differ from the runner's defaults. |
| `skip-review SESSION [--by user\|agent] [--reason TEXT]` | Skip the run's external code review: SIGQUIT now if it runs, queued until it starts otherwise (restart without it on Windows). |
| `check-plan FILE` | Can the runner execute this file: `verdict` (`ready`, `warnings`, `redesign`), `status` (`not started`, `in progress`, `complete`), `problems`, `warnings`, the tasks with checkbox counts. Mirrors the runner's parser. A warning names the open task boxes that only one side waits for: the current runner, or a runner before v1.7.0-windows.6. See `plan-check.md`. |
| `design create --desc TEXT --flow ID [--max-restarts N] [--no-context] [-- CLI ARGS]` | Start the runner's design creation (`--design TEXT`) as a session of kind `plan` with the mode `design`. `--flow` is required. TEXT gets the context block as `plan` does (`--no-context` leaves it out). It also gets one fixed request for the parts for the owner that `design check` requires (`designsession.OWNER_PARTS`), and before it the same line about the team chat as `plan`. A runner with no design step is refused (v1.7.0-windows.7 and `autopilot-setup`), and so is a second active `design create` of the same TEXT. A resume of the session uses the same argv. Every step of a `design` or `design-review` session reads the model key `design_model` (the runner flag `--design-model`), then `plan_model`, then `task_model`; a plain `plan` session ignores `design_model`. `doctor` shows its source in `cli_config.phase_sources` and `config-summary` in `phases`. |
| `design review FILE [--flow ID] [--max-restarts N] [-- CLI ARGS]` | Start the runner's review of an existing design (epic) file (`--design-review FILE`) as a session of kind `plan` with the mode `design-review`. With no `--flow` it is a standalone review, as `plan-review` is: watch it with `AP next <session>`. It reads no approval record: it runs for any existing file, also one that the user edited after a no. A runner with no design step is refused, and so is a second active review of the same file (`docs/x.md` and `./docs/x.md` are one file). |
| `design check FILE` | Can autopilot run this design (epic): `verdict` (`ready` or `redesign`), `title`, `problems` (each with a fix hint), `steps` (`id`, `title`, `depends_on`, `done_when`, `line`) and `waves` (the dependency layers; the steps of a cycle are in none). A step is a `### Story <id> — <title>` or `### Step <id> — <title>` section (id: a number with an optional letter; em dash, en dash or hyphen) with one `**Depends on:** none | <id>, <id>` line and one `**Done when:** <text>` line; the rest of the section is its scope. Problems: no steps, a duplicate id, an unknown dependency, a cycle, a missing or unreadable field per step, a heading that is almost a step heading, and a missing required part: the status table under the title, Goal, Non-goals, Today, Target architecture, Implementation steps (with a graph code block and a `**Note:**` under it), Open questions, Decision log. This command makes the full check, so an epic also needs the parts for the owner (`design.owner_problems`): one `**Why:**` and one `**Owner sees:**` line in each step, the columns `Proposed default` and `Effect` in the tables of Open questions, the columns `Alternatives considered`, `Why` and `Decided by` in the tables of the Decision log, and the section Risks and owner actions. A section with no question or no decision needs no table. The check of the conductor and the check after a `design-format` decision are full too. `design start` and `flow rebuild` do not require these parts, so an epic that the user accepted before they existed still starts. The number of active steps (planning, running, merging) has a limit ("The Limit of Active Stories"). The driver writes the story table (Story, Title, Depends on, State, Plan, Branch, PR) between `<!-- autopilot:steps -->` and `<!-- /autopilot:steps -->` under the status table and never reads it back. |
| `design step N --flow ID --state queued\|planning\|running\|failed\|blocked [--reason T] [--plan P] [--session SID] [--pr URL]` | Change the state of one story of the flow's design and record the given fields; returns `step`, `from`, `state`, `blocked`, `unblocked` and `ready` (the queued steps whose dependencies are all done, while a slot is free: "The Limit of Active Stories"). Allowed: queued → planning, failed, blocked; planning → queued, running, failed, blocked; running and merging → failed, blocked; failed → queued; blocked → queued, failed; the same state again only records the fields. `queued` in a flow with a conductor record opens an ended flow again and starts a conductor when none goes on with it; it also returns `conductor`, and `error` for a start that failed ("The Conductor"). `planning` needs every dependency `done` and a free slot. `done` and `merging` are refused: only `design merge` sets them. A failed or blocked step blocks every step that needs it (`blocked_by`); a retry (back to `queued`) frees the steps that nothing else blocks. A step blocked by hand stays blocked until it is queued again. A step that becomes failed or blocked moves its merge conflict (`conflicts`, `conflict_sha`) to `saved_conflict`, and a retry makes it active again. |
| `design start FILE --flow ID` | Start the epic of a complex flow: check the epic as `design check` does, but with no need for the parts for the owner (must be `ready`), check that the file is the accepted revision (`accepted_design`: the same path and Git blob hash; no approval, or a change after it, is an `error` that asks for the design-review question), check that publishing works (a remote, and `gh` or `glab` installed and logged in for its host; every story goes through a pull request), make `epic/<slug>` (`<slug>`: the design file name without its date) from the flow's base branch in the worktree `<parent>/workspaces/<repo>/<Design-title>` (an `epic/<slug>` branch that exists, here or on the remote, and that this flow did not make is an `error`; the git config entry `branch.epic/<slug>.autopilotflow` records the flow that made it, and Git drops it with the branch, so `design worktree`, `design merge`, `design publish` and a story `publish` refuse a branch that was deleted or made again), move the changes of the flow there (below), copy the untracked configs (`.ralphex/config`, `.agrouter/config`, `.autopilot/config`, `.ralphex/scripts/`) without a commit, push the branch and queue every story. The first start takes every file that changed since the `baseline` of the flow in this checkout: it copies them (and repeats the deletions) into the worktree, writes the design with its story table, then the `pending` backlog items and the items of the design stage with their README lines, makes one commit and marks those items `merged`. Then this checkout gets the moved files back as in HEAD. A file that had changes before the flow is copied and kept. A file that changed after its copy is kept. These stay and are not copied: the configs and runner scripts above, each file that another open flow of this checkout recorded ("The Files of Another Flow"), and a file whose committed version differs between this checkout and `epic/<slug>` (unless the epic version is the working file; a `docs/backlog/README.md` that stays gets only the new item lines). No move or commit takes `.ralphex/progress/` or `.ralphex/worktrees/`, also with no `.ralphex/.gitignore`. A flow without a `baseline` commits only the design and changes nothing here. The accepted bytes go to `<flow folder>/accepted-design.md`: a later start uses them when the design file is gone or is back at its HEAD version in this checkout. For a file of another checkout (the epic worktree) it uses them only when the file differs in the story table alone, so a revision with no approval is an `error`. Returns `epic`, `worktree`, `base`, `design`, `reused`, `commit`, `pushed`, `configs`, `moved`, `removed`, `kept`, `stayed`, `steps` and `ready` (`restore_problems` when a file could not be given back); the flow log keeps the four lists, and it names each file of another flow with that flow (`left`); `flow.json` gets `epic` (`branch`, `slug`, `worktree`, `base`, `path`, `remote`, `host`, `title`) and stage `steps`. A second call reuses the branch, the worktree and the recorded remote. It commits and pushes only the accepted design, and it changes no other file of this checkout. It is a journaled operation (`design-start`: `flows/<flow>/ops/design-start.json`, for one accepted revision; steps `branch`, `files`, `commit`, `restore`, `push`, `record`). After a stop, run the same command again: it commits and pushes once (`resumed: true`). When another revision was accepted meanwhile, the flow log keeps what the stopped start did, and the new revision starts. |
| `design worktree N --flow ID` | Reserve a story and make its worktree: under the flow lock the story goes from `queued` to `planning` (refused when a dependency is not `done` or no slot is free: "The Limit of Active Stories"), then the branch `{type}/<slug>-<id>-<story-title>` (`feature`, or `bugfix` when the title names a fix) is made from the current `epic/<slug>` in `<parent>/workspaces/<repo>/<Design-title>-<id>`, with the untracked configs. No config is written through a symbolic link of the worktree, or into a folder at the config path (`copy_configs`): the command then fails, also when `flow resume` makes a removed worktree again. The git config entry `branch.<story-branch>.autopilotflow` records the flow before the branch is made. A story branch that exists is reused only when that entry names this flow, or when it has no entry and `flow.json` records the branch for this story. Any other branch is an `error` that names it: rename or delete it, then run the command again. A refused or failed create changes no branch and queues the story again. A story in `planning` gets its worktree again (`reused`). Returns `branch`, `worktree`, `base`, `forked_from` (the epic commit) and `next`. Plan and run the story in that folder. It is a journaled operation (`design-worktree`: `flows/<flow>/ops/design-worktree-<sid>.json`; steps `reserve`, `worktree`, `record`). After a stop, run the same command again: the story stays in `planning` and gets its one worktree (`resumed: true`). |
| `design merge N --flow ID` | Merge one finished story into `epic/<slug>`, one merge at a time (`git.lock` in the flow folder). It needs the story's newest run session `done`, or `stopped` and ready, its `pr` and `published_sha` from a publish of that session after it ended in that status (a publish that found no request tool needs no `pr`: `pr_skipped`), and a published commit that `epic/<slug>` does not have yet. The story must also be `running` or `merging`, or `blocked` with a merge conflict. A stopped story is ready when `published_ready` has the commit of `published_sha` and no reason. The draft state of the request does not count. A stopped story needs CLI 1.3.0: an older CLI refuses each stopped story. So run `AP --version` before the `design merge` of a stopped story. For a version older than 1.3.0, give the user the upgrade step of [install.md](../../autopilot-setup/references/install.md), "Autopilot CLI", and do not merge until the upgrade is done. Two errors refuse a stopped story. (1) It has no `published_ready`, or the record is incomplete or for another commit: run `publish <session> --step <sid>` again, then `design merge`. (2) The record has reasons, and the error lists them: run `resume <session>`, wait until the run is `done`, run `publish <the new session> --step <sid>` with the session that `resume` prints, then run `design merge <sid> --flow <flow>`. When no reason needs a new run (such as `--draft`), run `publish <session> --step <sid>` again in place of the resume. It reads no checks, but it refuses a story that is `blocked` with no proof for its merge (`no_proof`, "The End Stages"): correct its checks and queue the story again. Before a new merge it reads the story branch on the remote: a commit that neither `published_sha` nor `epic/<slug>` has, or a remote that it cannot read, is an `error`. Then take the commits into the story worktree and run `publish <session> --step <sid>` again. A branch that the host deleted does not stop the merge ("The End Stages"). It stores `merging` with that commit, merges it with `--no-ff` in the integration worktree (never the local story head, which can move after the publish), adds the README links of the story's backlog items, renders the story table with the story `done`, commits the changed files (`docs(epic): story N done`, with the trailer `autopilot-merge: N`), pushes `epic/<slug>` and only then sets `done` (`merged_sha`) and queues the stories that its conflict blocked. The table and the README are built from the committed files (`HEAD`), never from the working files, and each file is replaced atomically. A design file in the integration worktree with an edit that has no commit (more than the story table) is an `error` before the merge, so a revision is never overwritten: run `design start` or restore the file. Returns `merged`, `state`, `published_sha`, `merge_commit`, `table_commit`, `pushed`, `retry`, `unblocked` and `ready`. An open merge in the integration worktree is saved and aborted first; a merge of the base that a fix attempt still works on refuses this command ("An open merge"). A conflict aborts the merge and blocks the story (`conflicts`, `merged: false`) and the stories that need it; merge `epic/<slug>` into the story branch, resolve, publish again, then merge. This also works for a `blocked` story with a `saved_conflict` (a timer blocked it). The commit that conflicted is refused until the epic has it. `design merge` and `design publish` refuse an integration worktree that does not have `epic/<slug>` checked out. A retry after an interruption checks the run again (a run resumed meanwhile must end `done`, or `stopped` and ready, and be published; a `done` run that added nothing after the merge commit needs no publish), skips the merge when the commit is already in `epic/<slug>`, commits only changed files and pushes only when the remote is behind: it never makes a second merge commit. One case needs no publish but a resume: the epic has the published commit and each commit of the story branch, and the newer run is `stopped`. A publish records nothing then, so the error says to run `resume <session>`, wait until the run is `done` and run `design merge` again. A retry also needs the stored `pr` (or `pr_skipped`, the mark of a publish with no request tool): when a later publish removed it, publish again first. After `done` it removes the story worktree and branches (`cleanup`, see "Clean-up of Merged Work"). Run it from the integration worktree, not from the story worktree. A `done` story returns `already: true` and tries the clean-up again. It is a journaled operation (`merge`: `flows/<flow>/ops/merge-<sid>.json`, for the story and its published commit; steps `begin`, `merge`, `table`, `push`, `done`, `cleanup`). After a stop, run the same command again: it continues at the first open step and reports the merge, the table commit and the push of the one operation (`resumed: true`). After a stop just after the `done` step set the story `done`, the rerun reports `unblocked: []`; `ready` lists the queued stories. When the story was published again after the stop, the flow log keeps what the stopped merge did, and the new commit is merged. Before it changes the integration worktree, a merge completes the unfinished merge of every other story first (`settled`: `step` and `state`, or `error` when that merge cannot finish now; the flow log keeps the error and the journal stays for that story's own `design merge`). |
| `design publish --flow ID [--body-file F] [--title T]` | The final pull request from `epic/<slug>` into the flow's base branch (never another branch; an error when the base is not on the remote or an open request of `epic/<slug>` goes into another base). A draft while a story is not `done` (`not_done`); a reused draft is marked ready when every story is `done` (`skipped` says why when that fails). First it writes the stored backlog items that no story merge brings any more (no story, or a story that is done, failed, blocked or queued) into the integration worktree, adds their README links and commits them. With every story `done`, it then moves the epic to `docs/designs/completed/` ("The Completed Epic"). Then it pushes `epic/<slug>`. The push and the request use the remote that `design start` recorded, also when another remote was added later. The title is the design title; the default body is the story table. Returns `pr`, `draft`, `base`, `pushed`, `skipped`, `backlog` (`items`, `commit`), `design` (the `path` of the epic now, and the `commit` of the move or null; null for a draft) and `flow_done` ("The Done State"); `flow.json` records `epic.pr`. The open request of `epic/<slug>` is looked up first; a lookup that fails is an `error` and opens no request: check the network and the login, then run the same command again. The request is recorded at once in `requests[<branch>]` of `flow.json`. This is the final request of the flow ("The Final Pull Request"): also by hand, a closed request blocks a new one, and the result has `request_state`, `request_url` and `request_step`. With a conductor record that did not end, this command only publishes, and an open flow stays open (`flow_done` is false): the epic gate ends it after its last look ("The epic step"). With no such record, the flow is `done` with the proof of the request: `proof_problem` says why there is none. A flow whose epic another flow took over is refused. It has no journal: after a stop, run the same command again. It first finishes the writes of the stopped publish ("A dirty epic worktree"). Then it finds the moved epic, the push (the remote has the commit) and the open request, so it moves the epic once, pushes once and opens one request. A file of a stopped publish that changed after the stop is an `error`: commit or restore it. Before the publish, and after an end, the driver removes the merged work of the flow ("The Clean-up of a Whole Flow"). |
| `config-summary` | The repository's setup property by property (executor, phase models with source local/global/default and mode, docs and wrapper style, router, external review, limits, local router limits, classifier key state, `notifications` (the names of the channels that are on), response-time overrides), `max_active_stories` (the limit of active stories in use), issues and file git states. |
| `config-unset FILE KEY [--section S]` | Comment a key out so it inherits again. |
| `set-docs --docs F... --doc-dirs D... [--replace-wrapper]` | Rewrite the `--doc` part of `claude_args` and regenerate an autopilot wrapper; a hand-written wrapper is kept unless `--replace-wrapper`. Changes nothing when `claude_args` holds an `--api-key` value: it would go into the repository config. |
| `catalog` | Models and efforts per CLI from the router config (global + local). |
| `probe codex-resume [--wrapper PATH]` | A manual check that a resume keeps the Codex session. It needs `codex` and `agrouter` on `PATH` and a generated `codex_command` (or `--wrapper`). In a temporary folder it runs `<wrapper> exec <options>`, reads `session id` from the stderr banner, resumes with `<wrapper> exec <options> resume <id> -` and reads the second banner. It prints both ids, `same_session`, the exit codes and the model and effort of each run when the banner shows them. A refused argv, a missing banner, an exit code other than 0, a run over 5 minutes or a resume that opens another session gives `ok: false`; a failed run also gives the stderr tail. It is a check only: no other command reads its result. `--report` and `--stop` belong to `host-lifetime` and are refused (exit code 2). |
| `probe account-resume --from FOLDER\|default --to FOLDER\|default [--cli claude\|codex]` | A manual check that a session resumes under another account folder (default `--cli`: `claude`). It makes two model calls with a real CLI. The two folders replace `CLAUDE_CONFIG_DIR` (or `CODEX_HOME`) over the clean environment. A login variable such as `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY` or `CODEX_API_KEY` can override the login of both folders: unset it first. In a temporary folder it starts a session under `--from` (Claude: `-p --output-format json`, model `haiku`, one turn, no tools; Codex: `exec <options>`), carries the session files to `--to` with `sessioncarry`, and resumes under `--to` (`--resume <id>`, or `exec <options> resume <id> -`). It prints `ok`, `same_session`, `session_id`, `resume_session_id`, `carry` (`copied`, `kept`, `older`, `problems`) and `error`, which holds fixed words and no CLI output. A failed call, a run over 5 minutes or another session id gives `ok: false`. Equal folders, a folder that is not there, or `--report`, `--stop` and `--wrapper` stop it (exit code 2); a CLI that is not on `PATH` stops it (exit code 1). It deletes no file of a profile. It is a check only: no other command reads its result. |
| `route-agent --flow ID --role R --type plan\|run\|review\|side --brief-file F --host claude\|codex` | Pick the model and effort of a subagent before it starts. No flow starts a subagent: the conductor runs each stage, and a decision model has its own route ("Routing of a Decision Model"). The type `side` is for the background subagent of a side task (`side start` routes its stored brief itself, "Side Work"); a decision model never gets it. Prints one JSON line: `model`, `effort`, `source` (`agrouter`, `rule` or `host-default`) and `reason`; a `null` value means the host default. It runs `agrouter --cli HOST --prompt-file F` with the `--doc` files of the runner config in decision mode (it starts nothing; fixed timeout 20 s). It maps the decision by family for Claude Code (`claude-haiku-5-5` gives `haiku`; the Agent tool takes `sonnet`, `opus`, `haiku` and `fable`) and passes the model id as it is for Codex. An effort passes only when `catalog` lists it for that model. A repository that uses no router (its `.ralphex/config` does not use agrouter, "No router" in setup) gets the host default and no agrouter call, also with a global classifier key. `--role` is a role name (`[a-z][a-z0-9-]*`, never a story id). There is no cache: each call asks agrouter again, so each brief gets its own route, and the output and the log line have no `cached` field. The classifier key comes only from the user settings: when the repository's `.agrouter/config` sets a `url`, an `api_key` or a `classifier_provider` other than `typesafe` or `openai` (the values that `autopilot-setup` writes), agrouter is not called (host default), so the key and the brief never go to a place or a provider that the repository chose (a config that is not a regular file, or is over 1 MiB, gives the host default too). The scan reads the file as the agrouter parser does (it cuts only at a newline and drops a byte order mark) and also with every Python line break. Agrouter opens the file again after the check: the backlog item `20261206-agrouter-refuse-repository-classifier-key` asks agrouter to enforce the rule itself. The driver reads each runner config layer once, so the source check and the paths use the same text. A `--doc` path from the repository's runner config must resolve inside the checkout (links followed), or it is dropped, and agrouter gets the resolved absolute path; paths from the user's global runner config may point anywhere. A failure, a timeout, a bad answer or an unknown value gives the host default and exit code 0. A failed agrouter call shows the tail of its stderr in the `reason`. Each call writes one `kind: route` line to the flow's `decisions.jsonl`; `report` lists them in `subagents`. |

`plan` and `run` add `--wait=900s` when no `wait_on_limit` is configured
(see `limits.md`), and refuse to start when ralphex.windows or agrouter is not
installed, with an error that names the missing tools and points to
`autopilot-setup`. A repository with a `.ralphex/config` that does not use
agrouter needs no agrouter. A login that the driver cannot check (an unreadable
`claude auth status`, a timeout, a command of your own, a sandbox without network) never
refuses the start: the Codex fallback takes over when it can, else the configured executor
starts and the session logs a note.

Pass extra runner flags after `--`, for example
`run --plan docs/plans/x.md -- --tasks-only` or `plan --desc "..." -- --plan-model=opus:high`.
Always run `plan` and `run` from the repository root.

Sessions live in `~/.local/state/autopilot/sessions/<id>/`
(`%LOCALAPPDATA%\autopilot` on Windows, `AUTOPILOT_STATE_DIR` to override):
`output.log` holds the CLI output across attempts (the runner output has
`[hidden]` in place of the notification secrets, "Secrets in Runner Output"),
`draft.md` the latest plan or design draft as printed by the runner, and
`draft-problems.md` the format problems of the latest design draft, when the
runner prints some.
Flows live in `<state>/flows/<flow>/`.

The supervisor writes `autopilot-draft.<session>.MD` in the configured plans
folder or `docs/designs/` before it reports the prompt. The uppercase suffix
keeps drafts out of the runner's `.md` file selection. The local Git exclude
file keeps drafts out of commits. A revision updates the same file. A replay
keeps any edits. The supervisor uses `draft-edited.md` in the session folder
if it cannot save the draft in the checkout.

The runner writes the approved `.md` document after acceptance. When the
runner finishes successfully, the supervisor checks that this file exists.
It removes the separate review copy if it still matches the last draft.
It keeps the review copy if it contains local edits or the final file is absent.

The main checkout and every linked worktree use one state root. When the
home state folder is not writable (a sandboxed host), the state goes to
`autopilot/` in the common Git folder (`git rev-parse --git-common-dir`),
which all worktrees share. A relative `AUTOPILOT_STATE_DIR` is resolved
once, against the main checkout (the folder of the common `.git`), and
written back as an absolute path for the child processes.

## The Setup State of doctor

```
local files and PATH ─┐
agent logins ─────────┼─► setup_gate {required, optional, ready} ─► setup_case
--setup: tool rows ───┘
```
**Note:** `doctor` collects the open items and then names one case. New work waits only
for a required item.

| Field | Content |
|---|---|
| `tool_check` | the report of `tools` (system, package manager, remote, tool rows). Without `--setup` it only looks up each file: no version or login run |
| `notify` | the channels of `notifications`: `on`, `unknown`, `channels`, `repo_path`, `repo_overrides`; never a value |
| `readable_secret_files` | the router configs with a key, and the global runner config with a notification secret, that other users of the computer can read; empty on Windows. Each one has a `chmod 600` line in `warnings` |
| `setup_gate` | `required` and `optional`, each a list of open items `{item, text, fix}`, and `ready` (no required item). No text has a secret. `epic` is a third list of the same form: `[]` or the item `epic_runner` (the runner has no design step). It is in neither `required` nor `optional` and never changes `ready` or `setup_case`; `flow kind ... complex` refuses with it ("The Gate for New Work") |
| `setup_case` | `new`, `problems` or `ready`; the first match wins |

| Required `item` | Open when |
|---|---|
| `ralphex`, `agrouter`, `git`, `python` | not installed, or with `--setup` it does not start; `agrouter` only when the repository needs it |
| `agent` | no agent CLI can do the work: not installed, logged out, a failed Codex sandbox check, or with `--setup` it does not start. The Codex fallback of Claude is sufficient. For a failed sandbox, `fix` holds its repair commands |
| `classifier_key` | the router is needed and no key is set |
| `router_place:<key>` | the router is needed and the repository `.agrouter/config` sets `url`, `api_key` or an unknown `classifier_provider`: the first two belong in the global config. The text names no value and no section of the file |
| `repo_config:<path>` | a repository config is missing |
| `notify:<key or channel>`, `notify:unknown_channel` | a notification setting stops every run |
| `repo_tool:<command>` | with `--repo-tools`: a listed tool is missing, does not start or has a wrong version |
| `config:<id>` | a user file sets a removed setting, or holds a value that is not valid (see "The Config Changes") |

A login that the driver cannot check never blocks: an unreadable `claude auth status`, a
timeout, or a sandbox without network. Such a login also adds no `setup_incomplete` line for
the executor. A command of the user (not `claude`, `codex` or the
router) has no login check. When it runs and refuses `--version`, `setup-check` does not know
its arguments, so it is "not checked" too. A refused list entry, a `repo_only` tool and an
unknown state never block.

The optional items are the other `setup_incomplete` lines (`partial_config:<path>`,
`review_model` for the external code review with Codex, else `advice`), `update:<tool>`
(with `--updates` or `--latest`), `gh` or `glab` (missing, broken or logged out),
`notifications` (no channel is on), `doc_drift`, `secret_file:<path>` and `config:<id>` (a
`new`, `default` or `choice` change). An optional config change keeps `setup_case` `ready`.

`doctor` and `config-summary` run the Codex sandbox check ("The Codex Sandbox Check" in
`reviews.md`). A failed check that does not stop new work is a `setup_incomplete` line with the
error and the repair commands, and an optional item (`review_model` or `advice`) whose `fix`
holds those commands.

| `setup_case` | When |
|---|---|
| `new` | the `classifier_key` item is open, or there is no runner config and no global router config |
| `problems` | a required item is open, or there is a `setup_incomplete` line, doc drift, a readable secret file, or a missing or logged-out `gh` or `glab` |
| `ready` | all other states. A newer version and notifications that are off keep `ready` |

## The Gate for New Work

```
new work ─► local items ─ none open ─► start
                 └─ one or more ─► error: each item with its fix, nothing starts
existing flow, resume, runner restart ─► no gate
```
**Note:** only new work waits. Work that exists already never waits for the setup.

| Command | Gate |
|---|---|
| `flow start` | yes |
| `plan`, `plan-review`, `design create`, `design review`, `run` with no existing flow | yes |
| the same with an existing flow; `resume`; a runner restart, a watchdog action, a limit recovery | no |
| a rerun that continues an open `run --new-worktree` journal | no |

A flow exists when it has a `flow.json`, or when a `session.json` of this repository records
its ID (a standalone flow: a later command passes the ID that the driver made). Any other ID
is new work. The gate checks the required items of the table above that need only files and
`PATH` lookups: `ralphex`, `agrouter`, `git`, `python`, `agent` (an agent CLI is there),
`classifier_key`, `router_place:<key>`, `repo_config:<path>`, `notify:*` and `config:<id>` (from the record of the
last detection and the user files; it writes no record). It starts no process, so it has no
login or sandbox check: `plan`, `plan-review`, `design create`, `design review` and `run` check both when they build the runner
command. For a new session of an existing flow, a failed Codex sandbox changes nothing: the
session starts and logs a note. The runner flags of the command count (see "The Effective Config"). The
error is one JSON line, `{"error": "the setup is not complete, ..."}`, with one line for each
item. No option skips the gate.

An epic has one more item, `epic_runner`: the runner is older than v1.7.0-windows.7 and has no
design step. It is no part of the gate above. `flow start --kind complex` refuses with it after
the gate and before the flow is made, so no flow folder stays. `flow kind --flow ID --kind complex`
refuses with it after the check of the pending state: a flow that is not `pending` gets the
"already recorded" error, and the flow stays `pending` after the refusal. The error lists the item
with its fix (run `autopilot setup-check` and install each item that it lists) and ends with the line "run flow kind again after
the upgrade". `flow start` makes no flow, so its line is "run flow start again after the
upgrade". `epic_items` finds the runner with `find_cli()` in the environment of the driver
process, as `doctor` does, and reads the cached version record; a missing runner (the gate says
that) or an unknown version never blocks. A SIMPLE flow, `plan` and `run` never read it.
`setup-check` shows the same advice as a row (see "The Final Check").

## The Effective Config

```
runner flags ─► .ralphex/config ─► global config (or the folder of --config-dir)
   wins                                                      loses
```
**Note:** the gate, `doctor`, `setup-check`, `plan` and `run` read the settings of one request
in this order.

| Runner flag | Effect |
|---|---|
| `--config-dir DIR` | `DIR` replaces the global runner config folder |
| `--codex` | the Codex executor. `claude_command` then starts nothing, so it asks for no router |
| `--claude-command CMD`, `--claude-args ARGS` | replace the two settings |
| `--external-only`, `--external-review-tool` | can block the Codex fallback |

Each flag with a value takes both forms (`--flag value`, `--flag=value`).

## The Final Check

```
launch environment ─► tools start ─► agent logins ─► local items ─► push dry run ─► ready
                                                         │
                                          --routing ─► one router decision
```
**Note:** `setup-check` uses each part that new work needs one time, with the `PATH` that a
run gets. Only `--routing` adds the paid router decision.

| Item | Ready when | Required |
|---|---|---|
| `ralphex`, `agrouter`, `git` | the command that a run selects starts (`AUTOPILOT_CLI` first for the runner); `agrouter` only when the repository needs it | yes |
| `python` | the interpreter that starts the supervisor is 3.9 or newer | yes |
| `agent:claude`, `agent:codex` | the CLI or the configured command starts and is logged in; for Codex, its sandbox check passes (the sandbox of the work, or of the reviews when it only reviews) | the executor; when Claude cannot work, the Codex fallback; with neither, both (one is sufficient) |
| `classifier_key`, `router_place:<key>`, `repo_config:<path>`, `notify:*`, `config:<id>` | the local items of the gate; with no open one, one row `classifier_key`, `router_place`, `repo_configs`, `notification_settings` or `config_changes`. `config:<id>` comes from the record: `config-changes` checks a corrected value again | yes |
| `router_decision` | only with `--routing`: the classifier answers one question with the key | yes |
| `git_login` | the push dry run shows that the remote accepts the login with no prompt | yes |
| `git_push` | never true: false for a read-only remote, else null | no |
| `repo_tool:<command>` | the listed tool is on the run `PATH`, starts and fits the wanted version | yes |
| `gh` or `glab` | it is logged in for the host of the remote | no |
| `epic_runner` | the runner has the design step (v1.7.0-windows.7 or newer, from the full version line of the runner of the launch environment, read from its version record; null when the version is unknown). It has `needed_for: "epic"` and starts no extra process | no |

`ready` of an item is true, false or null (the driver cannot check it). The top `ready` is
false only when a required item is false. A tool that the `PATH` of the chat has and the run
`PATH` does not is false, and its `fix` names the folder.

| Command of a run | How the check uses it |
|---|---|
| the runner, `claude`, `codex`, `agrouter`, `git` | starts it by its own name, also behind the router |
| a routing wrapper as `codex_command` | the file must exist and be able to start; it never starts |
| a command of your own from the global config or a flag | starts it with `--version`; its login is null. A script that names `agrouter` never starts |
| a command that a repository file sets, or a flag that points into the repository | looks it up only; null |

### The router decision

`--routing` is one paid decision. agrouter sends the question again after HTTP 429, 503 or
529, until its timeout, so one decision can be more than one paid request. Without the flag,
the report has no `router_decision` item. It also has none when the repository does not use
the router or no key is set (the `classifier_key` item says that).

```
repository .agrouter/config safe? ─► temporary folder with its own .agrouter/config
        │ no                              │
        ▼                                 ▼
   null, no start        agrouter --cli <CLI> --verbose -p "rename one local variable"
```
**Note:** the check starts agrouter only when the repository cannot send the key to another
place.

| Before a start | Result |
|---|---|
| the repository config sets `url`, `api_key` or an unknown `classifier_provider` | null; the text names the keys and says that runs send the key to the place that the repository chose |
| the repository config cannot be read | null |
| no enabled model has two or more efforts, or the model list of agrouter cannot be read | null |

The temporary config sets the effective `classifier_provider`, `[agrouter] timeout = 10s` and
`enabled = false` for each model of the CLI but one with two or more efforts. So only the
`effort` stage can ask. The models come from the template of agrouter and the global config.
The run gets the environment of a run and `AGROUTER_DEBUG=1`.

| Answer | `ready` |
|---|---|
| no `reason`, and exactly one stage with `skipped: false` | true |
| `classifier_unauthorized` or HTTP 403 | false: the key is refused |
| `classifier_no_key` | false: no key |
| an `agrouter: config:` error | false: a config problem |
| network, timeout, another status, another failure, no stage asked | null: the key is not refused |

The text holds only fixed words, the reason code, key names and the HTTP status, never the
output of agrouter.

### The push dry run

A public HTTPS remote can be read with no login, so the check uses a push:

```
git -c credential.interactive=false push --dry-run --no-verify --no-signed --no-follow-tags
    --recurse-submodules=no --porcelain <remote> HEAD:refs/heads/autopilot-setup-check-<random>
```

| Prompt source | Setting |
|---|---|
| terminal | `GIT_TERMINAL_PROMPT=0`, no stdin, a session of its own |
| askpass | `GIT_ASKPASS=` (empty), `SSH_ASKPASS_REQUIRE=never` |
| credential manager | `GCM_INTERACTIVE=never`, `credential.interactive=false` |
| SSH | `GIT_SSH_COMMAND`: the SSH command of the user plus `-o BatchMode=yes -o ConnectTimeout=8` (`-batch` for plink) |

| Answer of Git | `git_login` | `git_push` |
|---|---|---|
| success | true | null: push access not verified, a server rule can still refuse it |
| password prompt, failed login, 401, SSH key or host key refused, repository not found | false, with the fix | null |
| 403, permission denied to the repository, read-only deploy key, refused push of GitLab | true | false, optional: runs keep their commits local, and an epic stops at `design start` |
| network error, no network in the sandbox, timeout (15 s, the process tree ends), other | null | null |

With no remote or no commit, the report has neither item. No text holds the output of Git or a
URL.

## The Config Changes

```
tool file changed? ── no ──► version from the cache (no process)
      │ yes
      ▼
`--version` ──► version = recorded version? ── yes ──► nothing to do
                          │ no
                          ▼
                 read the template ──► compare with the record ──► open changes
                                                                       │
                                  `config-changes --answer` ◄──────────┘
```
**Note:** a version process starts only for a new tool file. A template is read only for a new
version. `doctor` and `config-changes` run this detection.

The record is `config-templates.json` in the state folder. Writes take its lock. When a sandbox
moves the state folder into `.git`, that repository has its own record.

| The record holds | Detail |
|---|---|
| the template of each tool | version, key names, built-in values, comment text |
| the removed list | each key that left its template, with the new keys of its section |
| open changes and answers | by the id of the change |
| the version cache | for each tool file: where its links end, size, times, version line |
| the check of each repository | for each tool: the checked version, times and sizes of the user files, the keys that are not valid |

It never holds a value of a user file, a secret or the error text of a tool.

`doctor`, `config-changes` and the launch read a tool version from the cache. `doctor --setup`,
`tools` and `setup-check` read it again and update the cache.

| Template | Source of the text | Source of the version |
|---|---|---|
| `ralphex` | `--dump-defaults` of the runner | its `--version` |
| `agrouter` | the file that agrouter writes into an empty config folder | its `--version` |
| `autopilot` | the driver | `data/VERSION` of the CLI (`resources.cli_version`); the plugin version is not read |

A template line counts when it is a key line, active or commented out. Prose does not count. The
first line of a key gives its built-in value. From the first repeated key to the next section
header, the lines are an example: only comment text.

| Kind | Reported when | Gate | Answers |
|---|---|---|---|
| `new` | the new template has a key that the record does not have, and no user file sets it | optional | `applied`, `keep` |
| `default` | the built-in value of a key changed, and no user file sets the key | optional | `applied`, `keep` |
| `choice` | the comment text of a key or a section changed (not only its line breaks) | optional | `applied`, `keep` |
| `removed` | the key left the template, and an active line of a user file sets it | required | `applied`, `keep` |
| `invalid` | the tool, or the driver for a response time or the story limit, proves that a key or a value is not valid | required | `applied` |

The user files are the global and the repository config of the tool. A repository that does not
use the router has no change of agrouter, and no agrouter starts there.

- With no record, the driver records the installed version and reports no change.
- A template that cannot be read changes no record and blocks nothing.
- A second upgrade keeps each open change, with the old side that the user knew. A change that
  goes back to that side closes. A key that left drops its open changes.
- A key that comes back leaves the removed list.
- The id is `tool:section:key:kind:digest`. An answered change does not come back. The digest
  of a `removed` or `invalid` change names its file.
- A `removed` change is read from the record and the user files. So it also shows for each
  repository that comes after the upgrade. It closes when the line is gone, or with `keep`,
  for that file only. A `removed` key that is also `invalid` shows only as `invalid`.
- An `invalid` change closes when its line is gone, or when a new check passes or no longer
  names its key. `applied` alone does not close it.

### The Validity Check

```
user files ─► safe copy in a temporary folder ─► the tool loads it ─► key in its error?
                                                                      yes ─► invalid
                                                       config loads ─► valid
                                                          all other ─► unknown
```
**Note:** the check never runs a run. It uses no key and sends no request.

| Tool | Command in the temporary folder | Proof |
|---|---|---|
| `ralphex` | the runner with a plan file that does not exist, in a folder with no Git repository | `error: load config:` that names a key of a user line |
| `agrouter` | `--api-key= -p <text>`, without `AGROUTER_CLASSIFIER_API_KEY` | `agrouter: config:` that names a section and key of a user line |
| autopilot | none: the driver parses the response times and the story limit each time | a value of `[timeouts]` that it cannot parse, or a `max_active_stories` of `[epic]` that is not a whole number of 1 or more |

- The copy has no comment, no secret, no `vcs_command`, no `notify_*` key and no `log_dir`.
  When a line can still set `vcs_command` or `notify_channels`, ralphex does not start.
- The check of a tool runs one time for each repository and tool version. It runs again only
  while a value is not valid and a user file changed.
- An answer that proves nothing blocks nothing, and it closes nothing. When no tool ran (no
  setting in the files, a timeout), nothing is recorded, so a later command tries again.

### The Write of a Change

```
--set ID ──► rules of the change ──► new text ──► tool loads the new setting ──► notification rows
                    │                                        │                          │
                    └──────────────► refused ◄───────────────┴──────────────────────────┤
                                                                                        ▼
                                                          diff ──► `--write`? ── no ──► end
                                                                       │ yes
                                                                       ▼
                                     write ──► `invalid`: check the files again ──► `applied`
```
**Note:** each rule is checked before a byte is written. A bad value never reaches a file.

| Flag | New text of the file |
|---|---|
| `--value`, `--value-stdin` | the line of the key gets the value; a missing line is added to its section; a missing or empty global file starts from the template |
| `--comment-out` | each line of the setting gets `# ` |
| `--rename KEY` | the line gets the new key; the value stays |

Only the lines of the setting change. Each other line, its line end and the file mode stay. A
repository file changes under the config lock. Write `--value=<v>` for a value that starts with
`-`.

| `error` | Rule |
|---|---|
| `unknown_change` | the id is no open change |
| `no_key` | the change is the text of a section: only `--answer` fits |
| `wrong_scope` | a `removed` or `invalid` setting changes only in its own file (`file`) |
| `no_repository`, `no_file` | `repo` needs a repository and, for a value, its config file; no target can be a folder or a pipe |
| `removed_key` | a removed key gets no new value |
| `not_set` | the file does not set the key |
| `not_a_candidate`, `already_set` | the new key is a candidate that the template has, and the file does not set it |
| `line_break` | no line break in a key, section, value or new name |
| `open_value` | no trailing backslash and no open quote: they take the next line |
| `personal_value` | a `notify_*` key or a secret goes only to a global file outside a repository |
| `invalid_value` | the tool, or the driver for a response time or the story limit, names the key of the new setting |
| `not_checked` | the tool gave no proof either way |
| `notification` | the result has a new notification setting that stops ralphex, or the written one still does (`keys`) |

- The tool loads the new setting alone, so another bad line cannot hide it.
- A secret, `vcs_command`, `notify_channels` and `log_dir` of agrouter have no tool check.
- A comment-out has no new setting, so only the notification rows check it.
- After a write the change is `applied`. An `invalid` change closes only when a new check of
  the files does not name its key.

## The Account Record

A limit belongs to an account. So a session, its limit episode and the chat of a
flow record the account that their process runs under. The record is
`{claude_config_dir, codex_home, orca_profile, account_id}`. Each of the first
three values is a path, an id or `default`. The record is not a token: it holds
no token, key, email or other value of the environment. `AP account` prints it.

`account_id` tells a new `/login` in the same folder. It is the first 12 hex
characters of the SHA-256 of `oauthAccount.accountUuid`. The source is the
`.claude.json` of the Claude folder (`~/.claude.json` for `default`). A missing,
damaged or unreadable file or field gives `unknown`, and an old record with no
field reads as `unknown`. An `unknown` id never counts as another account.

A record has two parts, and each one can change alone: `claude`
(`claude_config_dir`, `orca_profile`, `account_id`) and `codex` (`codex_home`).

| Where | Key | Meaning |
|---|---|---|
| `session.json` | `account` | The account of the launcher (`account.current()`). `resume` does not copy the old one (`account` is in `SESSION_KEYS`): it records the account that its caller gives, else the one that the switch of the chat gives (`chataccount.resume_account`), else the account of the chat that resumes. The launcher logs `account: <label>` as a `note` decision |
| `session.json` | `follows_chat` | Only in a session that an account switch started, in a session that a chat resumed on another account before the first switch was recorded (`chataccount.early_follows`), and in each later resume of them: the parts (`claude`, `codex`) that follow the chat |
| the limit episode (`state.json` `limit`) | `account` | The account of the supervisor environment. `limit_view` shows its label as `account`; an episode with no key (an old session) shows `unknown` |
| `flow.json` | `chat_account` | The record of the chat that watches the flow |
| `flow.json` | `chat_account_owner` | The id of the chat that `chat_account` belongs to |
| `flow.json` | `chat_account_at` | The time of the last change of the record |
| `flow.json` | `chat_account_since` | `{claude, codex}`: when the chat came to the folder of that part. The first record has none |
| `flow.json` | `account_switch` | The last change of the chat account ("The Account Switch" below) |

A session with no flow has the `flow.json` keys in `chat-account.json`, in the
folder of the first session of its resume chain (`restore_from`). So the holder
of these keys is a flow or a resume chain, and a resume loses nothing.

The supervisor starts with `account.env_for(record, hostenv.clean_env())`, so the
supervisor and the runner run under the recorded account on purpose, not by
inheritance: `CLAUDE_CONFIG_DIR` and `CODEX_HOME` are set from the record, or
removed when it says `default`.

The new-chat rule: the hook writes `chat_account` only for the owner chat. After a
profile switch the new chat has a new id and is not the owner, so its hooks record
nothing. Only `flow next` (with no flow: `next`) records the account of a new chat,
because it makes that chat the owner. Until then `chat_account` is the account of
the old chat, and the hooks of the new chat only offer the command.

### The Account Switch

When the account of the chat changes, the driver stops each session on the old
account and resumes it on the new one. It does not wait for the old reset. Two
parts do this: `chataccount.observe` records the change, and each poll of a watch
and each check of the watchdog runs one pass of `acctswitch.switch`.

```
 flow start · flow next (start) · hooks          next of a flow session, flow next, watchdog
        │ the account of the chat                        │ no account: they only run the pass
        ▼                                                │
 observe ─► chat_account + account_switch (one write)    │
        └────────────────────────┬───────────────────────┘
                                 ▼
 pass ─► each session on a left account: stop ─► resume on account_switch.to ─► outcome
                                 ▼
 decision of kind `switch` ─► ACCOUNT CHANGED (flow next, next, hooks) · flow recover · report
```
**Note:** only the left side reads the account of a process. A pass takes the
account from the stored record. So an old process with the old environment cannot
switch back.

Only the owner chat records its account. A runner process (`AUTOPILOT_SESSION`) and
any other chat record nothing. A host with no chat id is the chat of a flow or
session with no owner only. A waiting `flow next`
records only a new login in the folders that are stored. `next` of a session with
no flow records too.

| Key of `account_switch` | Meaning |
|---|---|
| `id` | The id of the change. Each new change gets a new id and empty `sessions` |
| `switched_at` | The time of the change |
| `to` | The newest account of the chat: the target of each move |
| `from` | Each value that the chat left, as `{part, value, since, until}`. A second change adds to this list |
| `sessions` | The outcome of each session, as `{outcome, text, at}` and, when there is one, `new_session` or `step` (what the user must do) |
| `settled` | The time when no session was left to move. The key `account_switch` itself stays |

A session moves when all of these are true:

- One part of its account has a value that the chat left, and differs from `to`.
- It uses that part. A Claude executor uses `claude`. A Codex executor or a Codex
  external review uses `codex`.
- It started while the chat used that value, or at most 120 s later
  (`LATE_LAUNCH_S`): a launch from an old process. After a new login in the same
  folder, the start time does not count. For a session with `follows_chat`,
  only that list counts.
- It is the newest session of its story and kind, and its flow does not stop.
- It has not ended.
- A lost session must also have work in its story. The story has no newer session
  of any kind. It is not `done`, `failed` or `blocked` (a merge conflict is work),
  and was not queued again after the session started.

Each other session stays: above all a separate runner account.

| Outcome | Meaning | Tried again |
|---|---|---|
| `moved` | It continues as `new_session` on the new account | no |
| `blocked` | A resume would lose ticked work with no commit, so it is not stopped | on each pass |
| `held` | The same, found after the stop. The session is stopped | after a new switch, or `AP resume` of the user |
| `failed` | It did not stop, or did not start again (also when its `resume` journal is damaged): `text` has the reason | after a new switch, or `AP resume` of the user |
| `ended` | It ended by itself, the user stopped it, or the flow stops | no |
| `long-limit` | It failed on a long limit before (`limit.handled_by` is `agent`). It is not moved, only named with `AP resume` | no |

**Note:** each row is one value of `outcome`. The switch is settled when no
session is ready, starting, `blocked`, `held` or `failed`.

| File | Holds |
|---|---|
| `sessions/<id>/switch.json` | `{switch, parts, target}`: the move of that session. An `AP resume` of the user takes the target from here while `switch` is the newest id |
| `sessions/<id>/move.lock` | Held from the start of a move to the end of its resume. `AP stop` waits for it, then stops the newest session |
| `switch-seen.json` (first session of a chain) | How many `switch` decisions the chat of a session with no flow has seen, and the id of that chat. A new chat hears again about a switch that is not settled. A flow has this count in its `seen.json` |
| `<state>/quota/login-<key>.json` | The time of a new login in a Claude folder: `quota-probe` ignores older records of that folder |

A running supervisor gets the message `{"switch": ...}` in its inbox. It logs the
event `switch`, stops its runner and exits with no end status. It sends no more
answers. So the session reads as lost, and the new supervisor restores it, without
the limit of the old account ("Resume and Recovery"). A user stop wins over a
switch, and a runner that ended with code 0 before the stop is `done`. The journal
and its crash points are in "The Account Switch After a Kill".

## The Launch Environment

```
chat environment ─► clean_env ─► account of the session ─► PATH rule ─► supervisor ─► runner
```
**Note:** `sessionlaunch.launch_env(record, path_rule)` builds this environment. The launch uses
it, and a check that must see what a run gets uses the same function.

New work gets a `PATH` with no folder that ends with the chat session that starts it
(`hostenv.without_session_folders`). All other folders stay, in their order. `clean_env` never
changes `PATH`.

| Folder that leaves `PATH` | Owner |
|---|---|
| `bin` beside a `session.json` | an older autopilot session |
| below `CODEX_HOME/tmp` (default `~/.codex/tmp`) | one Codex session |
| below `CLAUDE_CONFIG_DIR/plugins` (default `~/.claude/plugins`) | Claude Code plugin folders |

The key `path_rule` in `flow.json` and `session.json` records the rule:

| Launch | `PATH` rule |
|---|---|
| `flow start`, or a new session with no flow | on, and recorded |
| a new session of a flow | the mark of the flow; for a standalone flow, the mark of its newest session |
| `resume`, also by the watchdog or a limit recovery | the mark of the source session |
| a rerun that continues a `run --new-worktree` journal | the mark that the journal holds |
| a flow, session or journal with no mark (made by an older version) | off: `PATH` as it is |

The supervisor adds its own `bin` folder, and its runner restarts keep the `PATH` of the first
start.

## The `next` Report

Short text, one fact per line. The chat reads it with one `cat`.

````
session 20261116-162759-plan-a8c1 · plan · waiting · plan iteration 4 · claude-opus-5-5 (high)
----- update lines to post (post this block as is in the last message, then add 1 to 3 short plain sentences below it; a question stays last) -----
```text
⚠ Router warning: ...
```
----- end of update lines -----
PROMPT draft (id 14) · auto-answer at 17:15 (in 30 min)
recommended: accept (covers all feedback)
draft: <checkout>/docs/plans/autopilot-draft.<session>.MD
answer: AP answer <id> --prompt 14 --action accept | --action revise --text "..." | --action edited | --action reject
seq 14
````
**Note:** the first line is the state, then the update lines to post (in
one block between two marker lines, in the same form as `flow next`), then
the open prompt with its options and the answer command. A `question` lists
numbered options under `question:`.

The session of this example has no flow, so the chat adds its own short sentences. For
a session of a flow, the first marker line is the one of `flow next`:
`----- update lines to post (post this block as is in the last message and add no sentences of your own; a question stays last) -----`.

A plan review prompt adds its step to the `PROMPT` line and shows the plan,
the default and the findings:

```
PROMPT question (id 21) · plan review: which findings · auto-answer at 17:30 (in 15 min)
recommended: none registered; run AP recommend <id> --prompt 21 first
default on no reply: 1,3 (applies the critical and major findings)
plan: docs/plans/add-cache.md · round 1 · reviewer: External reviewer
question: Which findings should be applied?
findings:
  #1 CRITICAL: Task 1 - no test step
  #2 MINOR: Overview - wording
  #3 MAJOR: Task 2 - src/a.py does not exist, the code is in src/b.py
  1. All findings
  2. None
answer: AP answer <id> --prompt 21 --text "1,3" | --text "2-4" | --text "All findings" | --text "None"
```
**Note:** `#N` is the finding number for the answer. `1.` and `2.` are the
options of the question.

A design session (mode `design` or `design-review`, "The Design Session"
below) shows the same blocks with the names of the design:

```
PROMPT draft (id 9) · safety answer at 18:30, question add replaces it
draft: <checkout>/docs/designs/autopilot-draft.<session>.MD
format problems: ~/.local/state/autopilot/sessions/<id>/draft-problems.md
answer: AP answer <id> --prompt 9 --action accept | --action revise --text "..." | --action edited | --action reject
```
**Note:** the `format problems:` line comes only when
the runner printed check problems with the draft. A review prompt says
`design review: which reviewer` or `design review: which findings`, and
`epic: <path>` in place of `plan: <path>`.

| Last part | Meaning |
|---|---|
| `PROMPT <kind> (id N)` | The runner waits for an answer. `recommended:` shows the registered answer, or asks to register one. |
| `DONE · plan file: <path>` | The session ended well. A design session shows `DONE · epic file: <path>`. |
| `FAILED`, `LOST`, `STOPPED` | The last error, the recent error lines and the log path. `LOST` adds `last write:` (when the supervisor wrote last) and what to do: `resume: run AP resume <id> now, then AP next <the session that it returns>`, or `no resume yet, the user must look first: <reason>` (a folder or branch problem), or `no resume needed: <reason>` (a stop, an end or a newer session). A session that goes on as another one gives `RESUMED as <new id>: run AP next <new id>`. |
| `ACCOUNT CHANGED ...`, then `next: run AP next <new id> --catch-up` | An account switch moved the session. Run the command: it watches the new session. |
| `LIMIT ...` | A rate-limit episode with the reset time. |
| `NO NEWS · run AP next <id> again` | The timeout passed with nothing new. Post nothing. |

## The `wait` Report

| Field | Meaning |
|---|---|
| `status` | `running`, `waiting` (needs an answer), `restarting`, `done`, `failed`, `stopped`, `lost` (supervisor died), `switching` (only in `next`: an account switch moves the session now) |
| `seq` | Event counter. Pass it back as `--since` on the next `wait`. |
| `new_events` | Events after `--since`, each with its fixed `line` (null when the chat skips it): `task-start` (task, tasks, title, model, how, iteration, continued, steps), `task-done` (task, title, minutes, models, commit, subject, steps; only with the task's commit), `task-waiting` (task, title: all boxes ticked, the commit is not there yet; posted once, no wake), `all-tasks-done` (a task section on a plan with no open box; wakes the chat), `phase-start` (section, phase, model, how, `via: agrouter log` when read from the router's log; `noun: design` in a design session, so the line says `▶ Designing:` or `▶ Design review:`), `commit` (outside a task), `router-fallback` (agrouter could not route: `code`, `stage`, `message`, `fields` left to the CLI and their `defaults` with value and source), `router-warning` (other `agrouter: warning:` lines, not errors; only the first one of each run; `text` holds the reason of an `availability unknown:` warning that the runner wrapped onto the next line, and the update line explains a known reason such as `not_reported`), `state-restored` (`source`: `mirror` or `memory`; `flow_lost`), `stalled` (no runner output and no write to the agent's transcript, `~/.claude/projects/<cwd>/` or `~/.codex/sessions/`, for 20 min), `heartbeat` (a step without news for 30 min: minutes in the step, minutes since the last output, `active_min` since the last transcript write), `section`, `waiting`, `answered`, `auto-answered` (deadline passed; a `decide = 0` answer is `answered`, and `flow next` posts it from the question), `auto-answer` (question, answer: `no` to the plan's "Continue with plan implementation?", `Stop here` to the design's "Start the first story now?"), `plan-review` (an outcome or warning line of the runner's plan review: `text`, `warning`; `noun: design` for a design review, so the line says `Design review:`), `design-written` (`path`, `elapsed`: the result line of a `--design` session), `design-review-done` (`elapsed`: the end line of a `--design-review` session), `epic-problems` (`path`: the accepted epic fails the check, so the session ends with no start question; the problems are in `epic_problems` of the state), `needs-input` (free-text prompt without a default), `error`, `restart`, `restored` (session, attempt, kept: a new supervisor took a lost session over), `supervisor-restarted` (old, new: the watchdog resumed the lost session `old` as `new`), `switch` (switch, parts, old, new: the session stops for a change of the chat account and does not end), `limit`, `limit-cleared` (minutes, and the step, `model`, `how` and `before` it resumed on), `login` (tool, command, qid: the run is paused, "The Expired Login"), `login-restored` (tool, how: `answer` or `status`, minutes), `network` (tool: the run waits, "The Lost Network"), `network-restored` (tool, minutes), `agent-ended` (tool, what, commands: the number of ended commands, restart, max_restarts: "The Hung Agent"), `failed`, `done` (`plan_file`, `epic_file`), `stopped`, `stale-answer` |
| `updates` | The non-null `line`s of `new_events`, in order: what the chat posts |
| `auto_answer_in_s`, `auto_answer` | Seconds until the open prompt is answered by default, and its policy key. Null: never, a queue question holds the prompt, or no safe answer was there at the deadline (`waiting.needs_input`) |
| `flow` | Flow id shared by the sessions of one full run |
| `phase`, `section` | Friendly phase (`planning`, `implementing tasks`, `code review`, `external review`, `finalizing`) and the raw section header, such as `task iteration 3` |
| `tasks` | `{done, total, current_task}` from the plan's checkboxes, or null |
| `waiting` | The open prompt (see below) |
| `plan_file` | Plan created by a `plan` session |
| `epic_file` | The epic of a design session (`design` or `design-review`), relative to the repository when it is inside it; a design session never sets `plan_file` |
| `attempt`, `restarts`, `last_error`, `recent_errors` | Restart bookkeeping and the CLI's own error lines |
| `activity` | Last ten output lines without timestamps: the source for "what it is doing now" |
| `limit` | Active rate-limit episode (tool, message, `resets`, `resets_in_s`, `retries`, `next_retry_in_s`, `handled_by`, `account`: the profile label, `unknown` for an old session), or null. See `limits.md`. |
| `executor`, `model` | The run's executor (`claude` or `codex`) and what runs right now (`cli`, `model`, `effort`, from agrouter's `<log_dir>/agrouter.log` for every step; the router's selection line in the output or the Codex banner only when the log has none). Values agrouter left to the CLI are filled from the selection's `effective` part; `fallback` is set when routing failed |
| `account_changed` | Only in `next`, after an account switch: `lines` (the `ACCOUNT CHANGED` text) and, when the session moved, `new_session` and `next` (the command that watches it) |
| `heartbeat` | True when the timeout passed with nothing new: post nothing |
| `last_write` | When the supervisor wrote last, as local time |
| `resumed_as`, `resume`, `resume_problem`, `no_resume`, `needs_resume` | Set for a lost session only: the session that goes on for it, else the resume command, why the user must look before a resume, or why it needs none. `needs_resume`: the watchdog guards it, and no stop, end or newer session is in the way. `resumed_as` stays after the resume |
| `log` | Path of `output.log` |

`failed` events carry `reason`: `needs a fix before it can continue` (a
fatal error such as an unknown flag, missing file, refused key, uncommitted
changes or an existing worktree), `restart limit reached` (with
`category: hang` after an agent process that hung), `same error three
times with no progress`, `the worktree of the run was removed`, `the state
folder cannot be written`, `no network for 24h` (`category: network`),
`no claude login for 24h` (`category: login`; the text names the tool), or, with
`category: limit`, `no reset of the usage limit for 24h` or `the usage limit
resets at <time>, ...`. The `24h` is the value of the `[limits]` key. A
`failed` event of the watchdog has no `reason`: it has `category: watchdog` and
the text in `error`.

## Prompts and Answers

| `waiting.kind` | Fields | Answer |
|---|---|---|
| `question` | `question`, `options`, `free_text: true` | `--choice N` (1-based over `options`) or `--text "own answer"` |
| `choice` | `question`, `options`, `free_text` | `--choice N`, or `--text` matching an option; other text only when `free_text` |
| `draft` | `draft_file`, `edited_file`; `problems_file` in a design session | `--action accept`, `--action revise --text "feedback"`, `--action edited` (after changing `edited_file`), `--action reject` |
| `yesno` | `question` | `--yes` or `--no` |
| `text` | `prompt` | `--text "..."` |

A `question` or `choice` of the runner's plan review also has `review`:
`step` (`pick` for "Review the plan before implementation?", `apply` for
"Which findings should be applied?"), `round`, `plan_file`, `default`
(`answer` and `reason`: what the driver sends when nobody replies and no
recommendation is registered), and for `apply` the `reviewer` and the
`findings` (`n`, `severity`, `text`). A design session (mode `design` or
`design-review`) asks `pick` as "Review the design before planning?": its
`review` has `noun: design` and `epic_file` in place of `plan_file` ("The
Design Session"). Answer `pick` with `--text "External
reviewer"`, `"Same agent"` or `"Skip review"`, and `apply` with `--text
"1,3"`, `"2-4"`, `"All findings"` or `"None"`. Their response times are
`review_pick` and `review_apply`.

Answers are single lines: the driver joins line breaks with spaces. Revision
feedback that needs structure goes into `edited_file` instead, and
`--action edited` sends the diff to the planner as annotated feedback.

The plan session (also `plan-review`) answers "Continue with plan
implementation?" with **no** on its own, so planning never starts
execution by itself. A design session answers "Start the first story now?"
with **Stop here** on its own ("The Design Session").

### The Design Session

A session with the mode `design` (`design create`) or `design-review`
(`design review`) prints the headers, the menus and the review questions of
a plan session. So its prompts have the plan shapes. The supervisor reads
them with the changes below. Only the mode of the session selects them: a
plan session never reads a design line. The lines come from the runner
source of tag v1.7.0-windows.8 (questions 5 and 6 of the epic
`docs/designs/20261209-autopilot-ralphex-design-step.md`).

```
--design:         draft ─► design epic written: <path> ─► design review ─► created <path> ─► Start the first story now?
--design-review:  design review ─► design review completed in <t> ─► Start the first story now?
```
**Note:** the order of the runner. A `--design` session knows its epic
before its review question, from `design epic written: <path>`. A resumed
session with a written epic prints `epic already written by the previous run:
<path>` there. The result line comes after the review and confirms the path.

| Part | What the supervisor does |
|---|---|
| Draft | The runner prints `━━━ Design Draft ━━━` with the menu of a plan draft. The prompt is a `draft` with the same `draft_file`, `edited_file` and four actions. Its policy key is `design` (60 min, reminder 15 min before) in a standalone session. In a flow, the conductor starts a `design-prompt` decision for the review. It applies the recommendation for routine reviews. A critical review uses `Accept the epic draft?` with the `design` response time |
| Format problems | The runner prints `design draft still has check problems:`, one `- <problem>` line for each problem, then `design draft ready for review`. The supervisor writes them to `draft-problems.md` in the session folder and to `draft_problems` in the state. The draft prompt gets `problems_file` (null for a draft with no problems; a later clean draft deletes the file). `question add --session --prompt` with no `--details-file` uses it as the details file. The problems that the runner sends back to its own session (`design draft has check problems, sending them back ...`) never reach the user |
| Scan before the draft | The reader adds the output to the buffer before it scans the lines. So the draft prompt of a design session waits until the reader scanned each line of the buffer (`scanned_lines`). Then `problems_file` never changes after the prompt exists |
| Review pick | `Review the design before planning?` (a plan session reads only "Review the plan before implementation?"). `review` has `noun: design` and `epic_file` in place of `plan_file`. The key is `review_pick`, and the default is that of a plan review |
| Review apply | `Which findings should be applied?`, after `plan review round N` and `plan review findings:` as in a plan review. The key is `review_apply`, and the default is the CRITICAL and MAJOR findings |
| Epic under review | `epic_file`, else the newest `*.md` of `docs/designs` written since the session start. Never a file of the plans folder |
| Review lines | `design review skipped`, `design review found no issues`, `no findings selected, epic left unchanged`, `applying selected findings to the epic`, `design revised` (it counts in `review_revised`), `max design review rounds (N) reached`, and the warnings that name `design review`, `design revision`, `epic file` or `epic format` (`DESIGN_REVIEW_LINE_RE`). Each gives a `plan-review` event with `noun: design`: `• Design review: ...`, or `⚠` for a warning |
| Epic path | `design epic written: <path>` sets `epic_file`. On a resume, `epic already written by the previous run: <path>` sets it. The result line `design creation completed in <t>, created <path>` sets it again (it wins on a difference) and gives `design-written`: `✓ Design written: <path>.` A path inside the repository becomes relative to it; a path outside stays as it is. A `design-review` session starts with `epic_file` from its file. No design session sets `plan_file`, because the plan progress and the guard read it as a plan |
| Review end | `design review completed in <t>` (only `--design-review`) gives `design-review-done`: `✓ Design review completed in <t>.` |
| Epic with problems | The user can accept a draft, or keep a review result, that fails the check. Then the runner prints `the epic has problems, fix them first, ...` and one `- <problem>` line for each, and ends with no start question. The supervisor gives `epic-problems`: `⚠ The epic has problems, so no story of it can start: <path>.` The problems go to `epic_problems` in the state |
| Start question | `Start the first story now?` gets `Stop here`: the text for a `question`, its number for a `choice`. The decision log has `answer`, `by: autopilot` and the reason `the driver starts the stories itself`; the event is `auto-answer` |
| Phase lines | The runner headers stay the phases `planning` and `plan review`, because the model chain (`design_model`) reads them. The chat line says `▶ Designing:` and `▶ Design review:` |

`design-written`, `design-review-done`, `epic-problems` and a review warning are important
updates ("Grouped Updates"). A new supervisor keeps `epic_file` ("Resume
and Recovery"). The `done` event, the `wait` report and the `DONE` line of
`next` show it.

## How Prompts Reach the Driver

The CLI asks questions through `fzf` when it is on `PATH` and through a
numbered list otherwise. The supervisor puts a `fzf` shim first on the CLI's
`PATH` (in the temp folder of the runner, "The Runner Environment" below): it records the question and options, then exits as "no match", and
the CLI reads the typed answer from stdin. On Windows the shim is
`fzf.cmd`; the runner finds it through `PATHEXT` and Windows starts batch
files through `cmd.exe` on its own. The CI test launches it the same way
(resolved path, no shell). Draft review always uses the numbered list. `VISUAL`/`EDITOR` point at a shim that copies
the linked draft into the CLI's temporary file, which makes "Interactive
review" work without a terminal.

## The Runner Environment

A task of a plan runs shell commands, so the runner never gets a path of
the live state.

| Variable | Value for the runner |
|---|---|
| `AUTOPILOT_STATE_DIR` | `state/` in a new temp folder of the supervisor (unset would give the live default) |
| `AUTOPILOT_SESSION` | removed |
| `AUTOPILOT_MIRROR_FENCE` | the same temp folder, so a driver command of a task never reads or writes the state mirror of a real repository |
| `PATH` | `bin/` of the same temp folder first: the shims `fzf`, `autopilot-editor` and `autopilot-bus` |
| `AUTOPILOT_BUS_DIR` | `outbox/` of the same temp folder: the outbox of the team chat ("The Agents on the Bus"). Removed when the run has no outbox |
| `AUTOPILOT_AGENT` | `1`, also with no outbox: the mark of an agent. `bus say` of the owner refuses with it |

The shims `fzf` and `autopilot-editor` hold the session folder in their own text
and pass it to `_shim`. The shim `autopilot-bus` holds the outbox folder only, and no
path of the session or of the bus. The supervisor writes the shims again for
each attempt and removes the temp folder when it ends.

Each `run` launch (also `resume`) puts the section `## Safety rules for
every task (autopilot)` into the plan, above its first task, once. It
holds no checkbox. The plan context line of `plan` asks the planner for
the same rule. A new run also gets the section `## Team chat rules
(autopilot)` there. A `resume` does not add it ("The Agents on the Bus").

## The Retry Limits

`retry.py` reads the limits of each step from the `[limits]` section of the
autopilot config: the user file (`~/.config/autopilot/config`, or
`AUTOPILOT_CONFIG`), then `<repo>/.autopilot/config`. The two files are merged
key by key, and the repository file wins. `<repo>` is the repository of the
flow, never a story worktree (`retry.repo_of`). A run with no flow uses the
`limits_repo` of its session.

```
step key ──► shipped value of the step ──► common key ──► common default
```
**Note:** this is the search order for one value. The first value that exists
wins. So a shipped value wins over a common key of the user.

| Key | Meaning | Range | Default |
|---|---|---|---|
| `retries` | new tries after the first try (N retries permit N + 1 tries) | 0 to 50 | 2 |
| `retry_delay` | time between two tries | 0 to 24h | 5m |
| `wait` | longest time of one try | 1m to 168h | 30m |
| `story_decision_starts` | all decision starts of one story, with no granted start ("The extra attempt" below); it has no step form | 1 to 200 | 40 |
| `<step>_retries`, `<step>_retry_delay`, `<step>_wait` | the same, for one step | as above, but `final_check_wait`: 1m to 720h | the table below |

| Step | Shipped values | Keys that code reads now |
|---|---|---|
| `decision` | 1 retry, wait 60m | `decision_retries`, `decision_retry_delay`, `decision_wait` (also the time limit of the report model) |
| `fix` | delay 0 | `fix_retries`, `fix_retry_delay` |
| `ci` | 0 retries, wait 4h | `ci_wait` |
| `no_checks` | 0 retries, wait 5m | `no_checks_wait` |
| `host` | 30 retries, delay 1m | `host_retries`, `host_retry_delay` |
| `plan`, `design` | none | `plan_retries`, `design_retries` |
| `run` | 5 retries | `run_retries` |
| `conductor` | 5 retries | `conductor_retries`, `conductor_retry_delay` (the delay is for the end pass only: "The end pass") |
| `agent` | wait 4h | `agent_wait` |
| `agent_exit` | wait 10m | `agent_exit_wait` |
| `usage`, `login`, `network` | 0 retries, wait 24h | `usage_wait`, `login_wait`, `network_wait` |
| `answer` | 0 retries, wait 24h | `answer_wait` |
| `final_check` | delay 1h, wait 336h (14 days) | `final_check_wait`, `final_check_retry_delay` |
| `runner` | delay 30m | `runner_retries`, `runner_retry_delay`, `runner_wait` |
| `publish` | none | `publish_retries`, `publish_retry_delay` |
| `worktree` | none | `worktree_retries`, `worktree_retry_delay` |
| `record` | none | `record_retries`, `record_retry_delay` |

The three common keys and the key `story_decision_starts` have an effect too
(`retry.EFFECTIVE` is the list).

| Rule | Detail |
|---|---|
| A value | It must match completely. `never`, a bad value or a value outside the range counts as no value, so the search goes on |
| A bad or unknown key | One note in the flow log for each key, file and reason, with no value. `AP doctor` adds a warning. It blocks no work |
| A key with no effect yet | `AP doctor` adds a note. The config template marks it too |
| The report | `AP report` gives each effective key with its value and source (`limits`) |
| A new value | It applies at the next check. The used count and the start time stay |

**The limits of the CI checks.** One commit has one `ci_wait`, and all its runner
tries are inside it ("The CI Wait"):

```
publish ─► `ci_wait` (4h) starts ─► reads of the host ─► runner tries ─► the result
                                       │                    └─ `runner_wait`, `runner_retry_delay`, `runner_retries`
                                       └─ `no_checks_wait`, `host_retries`, `host_retry_delay`
```
**Note:** the limits of the two lower lines run inside `ci_wait`. None of them
starts it again. With the shipped values, 3 runner tries and their 2 delays take
2.5 h at most. So `ci_wait` holds them and the time of the tests.

| Limit | What it counts |
|---|---|
| `host_retries` | Failed reads in a row. A good read starts the count again. The CI record of the commit holds it, not `retry.json` |
| `runner_retries` | New starts of one CI job of one commit. The cause in `retry.json` is the commit with a hash of the run and the job name |
| `fix_retries` | New attempts of one fix cycle. Each fix makes a new commit with its own `ci_wait` |
| `retries` | Also the new heads in a row that the final request gets only from its base, but at least 1 ("The epic step") |

**The long waits of a session.** A wait for a usage limit, a login or the network
has one end. `lost` in `state.json` keeps the time of the first loss of each kind
(`supervisor/waits.py`):

```
first loss ─► `lost.<kind>` = now ─► the wait, also in a new supervisor
                                       │
              ┌────────────────────────┴───────────────┐
              ▼                                        ▼
      the work goes on                        `<kind>_wait` is over
      the entry goes: the next loss           the session is `failed`, and a flow gets
      has its own time                        a problem record with the action of the owner
```
**Note:** one more error of the same kind keeps the first time. A restart of the
supervisor keeps it too. So a series of short tries cannot wait for ever.

| Wait | Signs that the work goes on |
|---|---|
| `usage`, `login` | A prompt that is not the login prompt of the pause, a second section of one attempt, a finished task, a commit, the end `done` |
| `network` | The signs of the row "Progress" in "The Lost Network" |

The start of a runner and its first section are no such sign. A second section
counts only when it is past the point of the loss: `state.json` `lost_at` holds
the number of sections that the attempt had then. An earlier section can be the
work of another tool. `usage_retries`, `login_retries` and `network_retries` have
no effect.

**The last deadline of a question.** The timer of the queue works for the shown
head with a recommendation only. So the conductor runs `askdeadline.expire` on
each pass of an active flow, before it shows the next question:

```
asked (`created`) ────────────── `answer_wait` (24h) ──────────────► the end
             └─► shown ── response time `recovery` (15m) ─► the end
                          (key `recovery` with no recommendation only)

the end ─┬─ a recommendation ───► the question takes it, `by auto`
         └─ no recommendation ──► the question is `cancelled`, and its caller goes on
```
**Note:** the upper line needs no watcher, no chat and no shown question. It
counts at each position in the queue. A restart of the conductor keeps the start,
because `created` is in the record of the question. `flow resume` writes `resumed`
in each open question, and the times then count from it.

| Question | Its end |
|---|---|
| A recommendation and a response time | The timer of the queue when it is the shown head, else `answer_wait` |
| The key `recovery` with no recommendation | The response time after it is shown, else `answer_wait` |
| `[timeouts] recovery = never` | `answer_wait`, because the driver asks its own questions with this key |
| Another key with `never`, such as `draft = never` | None: the owner set it, so the question waits |
| `question extend --by`, or the reply `wait` | Not before the time that the owner gave, also after `answer_wait` |
| `question extend --never` | None: the owner holds this question |
| A question that the driver adds with `never` (`run-stopped`, "The Story Stages") | None: it waits for an answer, and `question extend` gives it no end |
| The login question of a session | `login_wait` ("The Expired Login") |

A question with no recommended option, but with an end, ends its reason with the
sentence `With no reply, the driver records a problem and goes on.`
(`decidebudget.no_option`).
A question whose answer journal cannot be read is left alone. `answer_retries` has
no effect.

**The limits of a publish and of a dirty worktree.** Both steps use the common
values: 2 new tries with 5 minutes between them.

| Limit | What it counts |
|---|---|
| `publish_retries`, `publish_retry_delay` | New tries of one push or pull request after a temporary server error. The cause is the run session, or for the epic the merge commit of the last merged story ("The publish and its request"). The base merge of the epic has its own count |
| `worktree_retries`, `worktree_retry_delay` | New looks at an epic worktree with changes that are not committed. The cause is the one of the final publish ("A dirty epic worktree") |

**The limits of the look after the end.** The driver looks for the merge of the final request of a `done`
flow ("The Later Merge"). A look is no try, so it has no entry in `retry.json` and no note.

| Limit | What it counts |
|---|---|
| `final_check_retry_delay` | The time between two looks |
| `final_check_wait` | How long the driver looks this often, from the end of the flow. Then it looks once a day. The reads of a closed request end here |

**The tries.** `flows/<flow>/retry.json` holds one entry for each step, subject
and cause: the start time, the try times and the next try time. A cause is a
stable ID (a commit, a session, a decision or a question), so two causes of one
story have two counts. Each try has an ID, so a second call after a kill counts
nothing twice. A fix cycle has one entry of the step `fix`: the subject is the
story, the cause is `<event>:<base>`, and the ID of a try is the ref of its
decision.

**The extra attempt.** The limits count the tries that the driver starts itself.
An answer that accepts a retry can add one fix attempt after the last one. The
answer of the owner adds it each time, and it also adds the decision starts of
this attempt when the story has none left. These granted starts do not count in
`story_decision_starts`. The answer of a timer adds one attempt for each event of
a story, and only while the story has a decision start left. "The accepted retry"
in "The End Stages" has the rules. No other step has an extra attempt.

**The next try.** Each try that waits gets one note in the flow log with its time
(`retry.note_next`): a try of the retry rule, and the next read of the checks
after a failed read of the host (`next` of the CI record).

**The problem records.** A problem is a note in the flow log with the key
`problem`: the ID `<class>:<subject>:<cause>`, a number, the time of the note
(`at`), the fields and the state `open` or `solved`. A record holds no secret. `retry.flush` completes a
note that a kill stopped. The driver cuts each text of a record at 200 characters, and the action of
the owner at 600. A command can follow a long path there. The record of `worktree` also has
`dirty_files`, the number of the files that are not committed (0 when `git status` fails). These
classes exist now:

| Class | Subject and cause | When it is `solved` |
|---|---|---|
| `decision` | The subject and the ID of a decision that ended with no usable start, or whose record is lost ("A Lost Decision Record") | A later decision of the same event and subject succeeds, or the real state shows that nothing is missing |
| `record` | The story (or `flow`), and the ID of a decision whose folder the driver has no access to | The driver has access again |
| `fix` | The story (or `epic`), and the event with its fix cycle that has no attempt or no decision start left. `ci-failed` of a story has the class `ci` in its place | The driver verified a fix for the same story and event, or the story is merged |
| `merge-save` | The open merge whose work the driver cannot save, so the merge stays open. The record names the files | The same merge is saved |
| `runner` | The story, and the commit with the CI job that got no runner | The check passes later |
| `ci` | The story (or `epic`), and the commit with no proof for its merge ("The End Stages") | The story is merged, or the final request can merge |
| `usage`, `login`, `network` | The story, `design` or `flow`, and the session whose wait ended ("Restart Policy", "The Expired Login", "The Lost Network") | A session of the same subject ends `done` |
| `agent` | The story, `design` or `flow`, and the session whose agent process hung with no restart left ("The Hung Agent") | A session of the same subject ends `done` |
| `network` | The story, `simple` or `epic`, and `publish` or `merge`: a step of the conductor whose wait ended ("The End Stages") | A publish, a merge or a base sync of the same subject works, or the story is merged |
| `story` | A `failed` or `blocked` story that waits for no other story, when no other path wrote an open problem for it after its newest requeue. The cause is the first of: the question of the block (`block_cause` of the step), its open question, its decision, its run or plan session, a hash of the time of the block. The record holds the reason, the stories that wait and the requeue command | The story is merged |
| `conductor` | `flow`, and a hash of `restart_mark`: the watchdog starts the conductor no more. The driver writes it before the record gets `refused`. The action is `AP flow conduct --flow <flow>`, and from the start of the end pass the command after the end ("The end pass") | A conductor that is not `refused` ends (the record is `done` or `stopped`) |
| `conductor` | `flow`, and `end`: each try of the end pass failed, so the driver ended the flow with no call of the host ("The end pass") | As the row before |
| `story` | A story that did not end before this last try, and `end` | The story is merged |
| `publish` | The story (or `simple`, or `epic`), and the cause of the publish: no try is left. For `simple`, the action names the command and the run branch. For `epic`, also the cause `merged-<head>`: the merged final request lacks a part ("A merged final request") | A later publish of this subject ends, also one by hand. For `epic`, also the end of the flow when the request can merge |
| `question` | `design`, `simple` or `epic`, and the question (or its key) that ended this part ("The end of a part with no reply") | For `simple`: the done run of the flow is published. The others stay open |
| `change` | `simple`, and the question about a wanted plan change that got no reply ("The SIMPLE Stages") | The user answers the next implement question. The publish of the run does not solve it |
| `worktree` | `epic`, and the merge commit of the last merged story: the epic worktree stayed dirty | The epic worktree is clean |

## Restart Policy

| Failure class | Detected by | Action |
|---|---|---|
| login | the wording of Claude or Codex for a login that stopped working | pause and ask the user; no restart is used ("The Expired Login") |
| network | a network error of the Claude or Codex CLI | wait for the network and start the same step again, up to `network_wait` (24h); no restart is used ("The Lost Network") |
| hang | an agent process with no sign of work, or one that does not exit after its session | end the agent process and go on with the run; each end uses one restart ("The Hung Agent") |
| fatal | unknown flag, missing file, authentication, uncommitted changes, existing worktree, wrong directory | stop, report `failed` |
| limit | the CLI's or router's limit wording, or an open limit episode | reset known: wait until the reset (+60 s), then start; this uses one restart. Reset not known: a check each 900 s, with no restart used. The wait ends at `usage_wait` (24h) after the first loss. A reset after that end gets no wait: the session is `failed` at once ("Long Limits" in `limits.md`). One limit can skip the wait: the Codex limit of the external review of a run (below) |
| transient | anything else | back off 30 s, 60 s, 120 s ... (max 600 s), restart |
| transient | a lost output reader, also with exit code 0 | stop the runner, then the same back off and restart ("The Lost Output Reader") |

**The Codex limit of an external review.** A run goes on with no external review
in place of this wait, or of this failure. Only the supervisor makes the choice
(`supervisor/limits.py`): no model and no question take part. The limit reaches it
in one of two ways:

| Runner setting | Runner line | How the driver skips |
|---|---|---|
| It waits on a limit | `rate limit detected: "..." in codex output, waiting ...` | It ends the review only: SIGQUIT. On Windows, it restarts the run with `--external-review-tool=none` |
| `wait_on_limit = 0` | `error: detected "..." in codex output` | The runner ends. The driver starts it again with `--external-review-tool=none` |

```
runner line names the tool: the wait line or the error line
        │
        ▼
run session, external review phase, tool is codex?  ── no ──► the limit row above
        │ yes
        ▼
the limit is late, or `rule: skip-review` is on?    ── no ──► the limit row above
        │ yes
        ▼
`skip_external` ──► the run goes on with no external review ──► `no_review`
```
**Note:** a Claude limit never skips the review, although Claude also works in
this phase. A later run uses the reviewer again.

A limit is late when its known reset is after the end of `usage_wait`. With no
known reset, it is late at the end of `usage_wait`. A run with no restart left is
not late for this reason. The rule does not end the review at once for `429 Too
Many Requests` or `at capacity`: these are short errors, so they count only when
the limit is late.

A rule, `AP skip-review` or a shorter `usage_wait` that ends before the reset,
when it comes while the driver waits for this limit, ends the wait at once. With
no known reset, the wait ends when the shorter `usage_wait` is over. Then the
runner starts with no external review. The cancelled wait uses no restart. When the supervisor is lost in a wait for this limit, its
own wait or a wait of the runner, and the review is dropped, the watchdog does
not wait for the reset: it resumes the session at its next check. The new
supervisor ends the review before it starts a runner.

A session allows `<step>_retries` restarts: `plan_retries` 2, `design_retries` 2
and `run_retries` 5 by default. With no `--max-restarts`, `session.json` keeps
`retry_step` (`plan`, `run` or `design`), and the supervisor reads the limit at
each check. So a new value applies to a live session, and the used restarts
stay. The flag keeps its number in `max_restarts` and wins. An old session with
no `retry_step` keeps its number.

The runner resumes from the first unchecked task, so a restart repeats no
finished work. Three identical failures with no new checked boxes stop the
session.

Each attempt starts clean: an open prompt of the exited process is dropped
(event `prompt-dropped`), together with its recommendation and deadline.
The restarted process asks again under a new prompt id.

```
attempt 1: ralphex <plan> --worktree ─► creates branch + worktree, ticks Task 1, fails
attempt 2: branch holds the plan? ─yes─► cwd .ralphex/worktrees/<branch>, ralphex <plan> (no --worktree)
                                  └─no──► ralphex <plan> --worktree again
```
This applies to older sessions started with the runner's own `--worktree`.
New runs use `--new-worktree` instead and restart in place inside their
folder.

**Note:** with `--worktree` the runner copies an uncommitted source plan into
a new worktree, over the branch's ticked copy. So once the branch holds the
plan, the driver continues inside the branch's worktree (recreating it
when the runner removed it) and drops `--worktree`. The runner then works on
the checked-out branch and keeps the ticks. With `use_worktree = true` in a
runner config this cannot be turned off per run, so the driver stops with
`restarting would lose the progress on the run branch` (see `recovery.md`).

### The Lost Output Reader

One thread of the supervisor reads the output of the runner (`supervisor/scan.py`).
With no reader, nobody sees a prompt, a limit or the end of a task, and the
session would stay `running` with no end. So the attempt loop checks the thread
(`supervisor/failure.py`).

```
the reader got an error ─────────────────────────────┐
the output ended, and the runner lives 5 s more ─────┼─► the reader is lost ─► stop the runner
the runner exited, and its reader had an error ──────┘                              │
                                                                                   ▼
                                                     category `transient`, one restart ─► the runner starts again
```
**Note:** there are three ways to lose the reader. Each one uses the normal
restart path and one restart of the session.

- After the exit of the runner, the supervisor waits 5 s at most for the last lines.
  Then it looks for an error of the reader.
- A reader of an old attempt can live on. Its lines go to the log only. A new attempt
  waits for the line that a reader scans now, so this line cannot signal the new runner.
  The wait is 60 s at most. Then no runner starts, and the attempt fails with `the reader
  of the last runner does not end its line`.
- The reader reads the router log only when it is a regular file: a repository names its
  path, and a pipe would hold the reader.
- Exit code 0 with a lost reader is not `done`: the lines that nobody read can hold a
  failure.
- The lines before the loss prove nothing. So they give no class `login`, `network`,
  `limit` or `fatal`, and no start with no external review.
- The error text is fixed: `the reader of the runner output failed`, or `the runner went
  on after the end of its output`. `supervisor.log` gets the type of the error and its code
  lines only, because the message of an error can hold a secret of the runner output.
- An error of an older attempt does not count for the attempt that runs now.

### The Session Resume

From ralphex.windows v1.7.0-windows.6, a restarted runner continues the
interrupted agent session when its inputs are the same ("The Session
Resume" in `limits.md`). `resumematch.py` holds the checks of the driver.
Nothing here blocks work.

| Part | Content |
|---|---|
| `cli.session_resume` of `doctor` | `yes`, `no` or `unknown` (the version cannot be read). With `no`, `warnings` says that a restart repeats the interrupted step. |
| Resume `warnings` of `doctor` | With the Claude executor: a `claude_command` other than `claude` or `agrouter`, `agrouter` with no `exec claude ... --` in `claude_args`, and `--no-session-persistence`. With each executor: `use_worktree` is true, and a `.ralphex/` with no `.ralphex/.gitignore`. A hand-written Codex wrapper without the forward has its own warning. No warning holds a config value. |
| `notes` of `doctor` | One line for each phase key that pins a model: ralphex still sends the pin on a resume. |
| `runner_command` in `session.json` | The file name of the command of the executor. `resume` keeps `argv`, and reads `executor` and `runner_command` again from the configs of now. |
| Decision `session not resumable: executor changed` | A start whose executor or command differ from the session before: the source of a `resume`, else the newest session of the same kind, folder and target that is not `done`. Also at the Claude to Codex fallback of the supervisor. The reason names the old and new values. A session with no `runner_command` compares the executor only. |
| Decision `exact resume lost: the plan got the safety rules` | A `resume` that put the safety section into the plan. |
| `plan_got_rules` in `session.json` | The old session of such a `resume`. The driver writes it before it changes the plan, so a rerun after a kill logs the decision too. |

## The Expired Login

A restart cannot repair a login that stopped working. So the driver pauses the
session at its step and waits for the user.

```
failed attempt ─► login wording in the last 15 lines? ─no──► fatal, limit or transient
      │ yes
      ├─ Codex, in the external review of another executor ──► restart without the review
      ├─ Claude "Not logged in", Codex can take the work ────► restart with the Codex executor
      └─ else ─► pause ─► event `login` + notification + one question
                   │
                   ├─ the user answers ───────────────┐
                   └─ the login status gets good ─────┴─► event `login-restored` ─► same command
```
**Note:** the first three lines choose what happens. Only the last branch
waits. It ends with the same runner command, which goes on at the first
unchecked task.

| Part | Rule |
|---|---|
| Detection | Long phrases of one CLI match the last 15 lines joined with one space, so wrapped text matches. `Failed to authenticate` counts only with `API Error: 401` or `403`. A short text such as `Not logged in` counts only in the shape of a line of a CLI. Text that names no tool belongs to the tool of the step. |
| Category | `login` comes before `fatal`. The error text of the session is fixed text, with no line of the runner. |
| Question | One untimed question of `autopilot` for each tool and account in the flow (`login.lock`). It has no recommendation. `recovery` and `answer_wait` do not end it: only `login_wait` does. A session of no flow with `flow.json` shows the same text as its own prompt, with no time limit. |
| Notification | The script sends it with the login command, unless wake is `off`: the chat can have the same login problem. |
| Status | `claude auth status --json` or `codex login status`, each 60 s. Only the login flag and the expiry are kept. |
| Resume | On the user's answer, or when the status changes from the first one to a good one or to a new expiry. |
| First status | `state.json` `login.first`. A supervisor that restores the pause keeps it. |
| Limit | `login_wait` (24h) after the first loss, the driver looks at the login one last time. Then the session is `failed` with the category `login`, and no runner starts. The time of a sleep of the machine counts. In a flow, the problem record names the login command. |
| After the limit, in a flow | The conductor handles the session as each other failed one. With no reply, a story of an epic is `blocked`, and the other stories go on. The design stage and a SIMPLE flow end ("The end of a part with no reply"). The problem stays open until a later session does the work, so the flow ends `incomplete`, and its final request is a draft. |
| Stop or account switch | The pause ends and this supervisor starts no runner. |
| End of the pause | The question is cancelled when no other session waits for it, also at the limit. A resume on another account drops the pause and cancels it in the same way. |

**Note:** each row is one rule of the pause. A status that is good already at
the start of the pause starts nothing: without this rule, a run could fail and
start again with no limit.

The question, the events and the notification name the tool and the config
folder only. They hold no account name and no email.

## The Lost Network

A restart cannot repair a lost network, for example after a laptop sleep. So
the supervisor waits and then starts the same runner command again.

```
failed attempt ─► login error? ─no─► network error? ─no─► fatal, limit or transient
                                          │ yes
                                          ▼
      event `network` ─► pause ─► check the network ─on─► start the runner
                           ▲          │ off                  │       │
                           ├──────────┘        network error │       │ progress
                           └─────────────────────────────────┘       ▼
                                                            event `network-restored`
```
**Note:** the loop on the left is the wait. The runner goes on at its step, and
no restart is used. The wait ends when the work makes progress.

| Part | Rule |
|---|---|
| Error, Claude | `API Error:` with `Can't reach the API server`, `Unable to connect to API. Check your internet connection`, or `Connection refused` with `a firewall or proxy may be blocking it`. |
| Error, Codex | `stream disconnected before completion: error sending request`. |
| Shape | The error starts a line in the last 15 lines, and only lines of the runner follow. A quoted phrase does not count. An error that the CLI got over does not count: its text follows there. |
| No network error | A certificate error and a proxy login error. They keep the other rules. |
| Category | `network`, after `login`. The error text of the session is fixed text, with no line of the runner. It spends no restart and does not count for "same error three times". |
| Pauses | 30 s, then twice as long each time, 5 min at most. After a sleep of the machine, 30 s again. No pause goes past the end of the wait. |
| Check | One TCP connection with no data: to the system proxy, else to the base URL of the tool (`ANTHROPIC_BASE_URL`, `OPENAI_BASE_URL`), else to its API host. |
| A wrong check | The runner also gets a try each 30 minutes. |
| Record | `network` in `state.json`, with the start time of the wait. The next supervisor of a lost one keeps it. |
| Progress | A finished task, a commit, a ticked box, a second section in one attempt that is past the point of the loss, or the end of the run. A usage limit, a refused login and a prompt show that the API answers. Each one ends the record. |
| Limit | `network_wait` (24h) after the first loss, with no progress, the run is `failed` with the category `network`. The sleep of the machine in a pause does not count. At the end, one last check comes: with the network back, the runner starts. In a flow, the problem record names `AP resume <session>`. |
| Stop or account switch | The wait ends and this supervisor starts no runner. |

**Note:** each row is one rule of the wait. A runner that starts and fails on
the network again goes on with the same wait, so the chat gets one line.

## The Hung Agent

The runner waits for its agent process (`claude` or `codex`). When this process
hangs, the runner waits with no end. So the supervisor looks at the agent in each
attempt (`supervisor/hang.py`) and ends it when it hangs.

```
output and transcript quiet for `agent_exit_wait` (10m) ─► look at the process table
                                                                  │
     ┌──────────────────────────────┬─────────────────────────────┤
     ▼                              ▼                             ▼
  `works`                        `ended`                       `silent`
  all other cases,               the session is over, and      no sign of work for
  also each doubt                no command runs               `agent_wait` (4h)
     │                              │                             │
  no action                      end the agent process         end the agent process and
                                    │                          each process below it
                                    └───────────┬─────────────────┘
                                                ▼
                         event `agent-ended`, one restart used ─► the runner goes on
```
**Note:** the supervisor never ends the runner here. The runner goes on with its
next section, or it exits and starts again. Finished tasks and commits stay.

| Part | Rule |
|---|---|
| Sign of work | New output of the runner, or a new entry in the transcript of the agent or of one of its subagents. A command that runs is no such sign. |
| Agent process | The nearest process below the runner with the program name `claude` or `codex`. A command line that only names one of them does not count, so a wrapper such as `agrouter` is no agent. |
| Transcript | The one that the session id of the command line names. Without an id, the only one of the same folder that began after the process. |
| `ended` | The last entry ends the session: `end_turn` of Claude, with only hook results, `system` entries and notes after it, or `task_complete` of Codex. No command of the agent runs. All is quiet for `agent_exit_wait`. |
| `silent` | No sign of work for `agent_wait`, also during a long command. A command that needs more time than this needs a larger `agent_wait`. |
| Doubt | The answer is `works`: the process table cannot be read, no agent or two, no transcript or two, or an unknown last entry. |
| Before each signal | The supervisor keeps the start token of each process from its look. A process with another token then gets no signal, because another process has its pid. Before an end, the look reads the process table again: a process that is no longer below the runner or the agent gets no signal. |
| Second check | The answer is `works` when the agent process is now a younger one with the same pid, or the transcript, also of a subagent, has a new write. For `ended`, a new command also gives `works`. New output of the runner during the look stops the end too. |
| No check | While a prompt is open or the runner waits on a usage limit. The waits for a login and for the network are between two attempts. |
| Sleep of the machine | It does not count: more than 120 s between two checks is a sleep. |
| How it ends a process | SIGTERM, then SIGKILL after 5 s. On Windows, `taskkill /F` for each process. |
| Restart | Each end uses one restart of the session (category `hang`). The exit of the runner that follows uses none, starts the runner again at once, and does not count for "same error three times". |
| No restart left | The agent process ends all the same. When the runner then exits, the session is `failed` with the category `hang`. In a flow, the problem record has the class `agent` and names `AP resume <session>`. |

**Note:** each row is one rule of the check. The driver ends a process only when it
is sure which one is the agent and which transcript belongs to it.

## Kill Safety

A kill (SIGKILL, a reboot, a power loss) can stop a command at any point.
It must leave no half state. Run the same command again: it continues at
the step where the kill came and repeats no finished side effect.

### Durable Writes and Logs

The driver writes every state file through `common.atomic_write`
(`write_json`, `write_text_atomic`). It writes a hidden temp file in the
same folder, syncs it (`F_FULLFSYNC` on macOS), replaces the old file with
`os.replace` and syncs the folder. After a kill the file holds the old or
the new content, never an empty or torn one. `common.make_dirs` syncs the
parent of each new folder, so a power loss cannot remove a new folder whose
files are synced. Windows has no folder sync: the driver skips it there,
and also when a folder cannot be opened.

The JSON-lines logs (`decisions.jsonl`, `events.jsonl`, `ops.jsonl`) use
`common.append_jsonl`. It takes the log lock (`<log>.lock`), cuts a torn
last line back to the last newline, then writes the new line and syncs
it. `common.read_jsonl` skips a torn or bad line, also one that ends inside
a UTF-8 character. So a log never keeps a bad line in its middle. The log of the
message bus is the exception (`cut=False`): the driver deletes nothing there, so a torn
line gets a line end and stays, and the reader counts it.

`file_lock` stores the owner pid and its process start token. On Linux the
token is the boot id and the start tick, because the start time that `ps`
prints moves when the clock is set. After the stale time (60 s) it takes
over the lock of an exited owner, a lock whose pid now belongs to another
process, and an empty or torn lock file. It never takes over the lock of a
live owner. An empty lock file is taken
over only after 1 s, also when the stale time is 0. The supervisor appends each event to `events.jsonl`
before it saves `state.json`. At start it replays the events that a kill
kept out of `state.json`.

### Journals and Step Markers

Each multi-step operation keeps a step journal (`journal.py`): the file
`<kind>[-<key>].json` in an `ops/` folder.

| Folder | Operations |
|---|---|
| `flows/<flow>/ops/` | the operations of a flow |
| `sessions/<id>/ops/` | the publish of a single run, the resume of the session, the account switch of a resume chain with no flow |
| `<state>/ops/` | a `run --new-worktree` without a flow (its session folder does not exist yet) |

The rule: check the side effect, never repeat it. Each step first looks
for its side effect (a pushed branch, an open pull request, a merge
commit, an answer that reached the runner). When the side effect is there,
the step stores what it found (`how: found`) and does not do it again.
Else it does the work (`how: ran`). Then it writes its marker. A check
that cannot decide (a lookup error) stops the step: the work never runs
after an unclear check.

A journal stores its `params`. A rerun with the same `params` continues
the journal (`resumed: true` in the output). A journal with other
`params` and no marked step is replaced, and `ops.jsonl` records it as
`superseded`. A journal with marked steps is never dropped. The
operation first settles each recorded side effect, then starts again.
When it cannot settle them, it stops with an error and changes nothing.

The operation deletes its journal when it ends. A visible result (a
decision line, a flow record, `session.json`) carries the operation id
`op_id`: a hash of the kind, the key and the `params`. The step that
writes the result looks for its `op_id` first. So a rerun after the delete
logs no second result.

Each operation holds its operation lock (`<kind>[-<key>].lock`, beside the
journal) from the first journal lookup until the journal is deleted. Take
the locks in this order: the operation lock, then `git_lock`, then the story
publish lock, then `places.lock`, then the lock of a record (`flow.lock`, and
`side.lock` inside it). `journal.op_lock` refuses an operation lock inside `git_lock` and
the publish lock.

| Operation | Operation lock | Also held |
|---|---|---|
| `run --new-worktree` | `new-worktree-<hash>.lock` in `flows/<flow>/ops/`, else in `<state>/ops/` | `git_lock` for each git step |
| single-run `publish` | `sessions/<id>/ops/publish.lock` | `git_lock` for the push |
| story `publish` | `flows/<flow>/ops/publish-<sid>.lock` | the story publish lock |
| `design start`, `design worktree` | `flows/<flow>/ops/design-start.lock`, `design-worktree-<sid>.lock` | `git_lock` |
| `run --step` | `flows/<flow>/ops/run-step-<sid>.lock`, until `mark-running` is marked | `git_lock` for the git steps |
| `design merge` | `flows/<flow>/ops/merge-<sid>.lock` | `git_lock` and the story publish lock |
| queue answer | `flows/<flow>/ops/answer-<qid>.lock`, inside the queue lock `questions.lock` | none |
| `resume` | `sessions/<old id>/ops/resume.lock` | `git_lock` for the launch of a story run; the queue lock for `rebind`; `decision.lock` for `decision-head` |
| account switch | `account-switch.lock` in `flows/<flow>/ops/`, else in the `ops/` folder of the first session of the resume chain; it never waits | `sessions/<id>/move.lock` for each session that it moves, and the locks of `resume` inside it. `stop` takes `move.lock` too |
| `flow wake` | `flows/<flow>/ops/wake.lock`, for each change of `wake.json` | none |

**Note:** the table shows which lock each operation takes first. Every
operation takes the other locks inside its operation lock, never before it.

`places.lock` of the state root is one lock for the work places of all flows
(`gitlock.places_lock`). `side start` holds it from the check of `--dir` or `--repo` until the
task is in the record. The clean-up holds it from its last look at the records to the end of the
removal. So no side task takes a folder that goes away.

The clean-up of a whole flow holds three locks for each removal, in this order: `git_lock`,
`places.lock` and `flow.lock` (`gitlock.clean_locks`). A requeue (`flowreopen.reopen`) and a new
question (`flowdone.reopen`) take `flow.lock`, so none of them comes between the last check and the
removal. No lock is reentrant. So the code inside writes `flow.json` with `creation.save` and never
with `edit_flow`, which would wait for its own lock.

`sessions/<id>/move.lock` is not an operation lock. `stop`, a restart of the
watchdog and an account switch hold it. `stop` also holds `ops/resume.lock`, because the `resume`
child of a killed watchdog goes on. A `stop` waits for the end of a restart, and a check of the
watchdog skips a session that a `stop` holds. The watchdog holds the lock from
its decision to the end of its `resume` child. That child takes the locks of
the `resume` row. `stop` and the watchdog take over the lock of an exited owner
at once.

A step of an open decision holds `ops/resume.lock` of each session of the resume
chain while the driver reads the newest session, ends the decision, begins the
wait or starts a model (`control.no_resume`). It reads the chain again after the
locks, so a session that a resume added in between gets a lock too. The driver
never waits for this
lock: with a busy lock, the step gives `running` and the next pass tries again.
The resume takes the lock of the decision (`decision.lock`) inside its own lock, for
the step `decision-head`. It waits at most 5 s, because the recovery of a lost
record holds that lock and waits for `ops/resume.lock`. A busy lock leaves the
journal of the resume open: the same command goes on.

### The Journaled Operations

| Operation | Journal | `STEPS` |
|---|---|---|
| `run --new-worktree` | `new-worktree-<hash of repo and plan>.json` | `worktree`, `copy`, `commit`, `restore`, `reserve`, `launch` |
| `publish` | `publish-<sid>.json` (story), `publish.json` (single run) | `backlog`, `prepare`, `push`, `record-push`, `pull-request`, `record` |
| `design start` | `design-start.json` | `branch`, `files`, `commit`, `restore`, `push`, `record` |
| `design worktree` | `design-worktree-<sid>.json` | `reserve`, `worktree`, `record` |
| `run --step` | `run-step-<sid>.json` | `reserve`, `launch`, `mark-running` |
| `design merge` | `merge-<sid>.json` | `begin`, `merge`, `table`, `push`, `done`, `cleanup` |
| queue answer | `answer-<qid>.json` | `post`, `log`, `accept`, `save` |
| `resume` | `resume.json` in the folder of the old session | `stop-orphan`, `carry`, `decision-head`, `launch`, `rebind`, `record-step` |
| account switch | `account-switch.json` | `stop`, `resume` |
| `flow wake` | `wake.json` in `flows/<flow>/ops/` | `record`, `log` |
| the create of the final request | `final-request.json` in `flows/<flow>/ops/` | none |

**Note:** each row is one operation. A rerun of the same command skips the
marked steps and continues at the first open step. `design publish` has no
journal: `HEAD` of the integration worktree shows the moved epic, `epic.writes`
of `flow.json` has the files of a write that a kill stopped ("A dirty epic
worktree"), and its push and its pull request check the remote state. Its create
of the request waits for a create that a kill left at work ("The final request"
below). The account
switch has its two steps for each session that it moves (`stop-<session>` and
`resume-<session>`), and each poll is a rerun.

### The Runner Receipt

The supervisor delivers an inbox answer in this order:

```
inbox/answer-<qid>.json ─► `sending` line ─► send to the runner ─► `answer` line (receipt) ─► unlink the message
```
**Note:** the inbox message stays until the receipt is logged. A failed
send keeps the message and logs the error.

The `answer` line in the session `decisions.jsonl` is the receipt. When the
supervisor starts, it settles each message that is left in the inbox:

| State after a kill | Action |
|---|---|
| The `qid` has a receipt | Unlink the message. Send nothing. |
| A `sending` line, the prompt is closed by this `qid` | The runner got the answer. Log the receipt with `how: found`. |
| A `sending` line, the prompt is still open | Send the answer again. |
| No receipt, the prompt is closed by another answer | The answer is stale. Send nothing. |

### Resume and Recovery

A kill can leave a lost session: its supervisor is dead (the pid is gone or
belongs to another process), but its status is not `done`, `failed` or
`stopped`. Three parts continue it:

```
AP flow recover ─► one action for each lost part                               recover.py
      │ resume
      ▼
AP resume ─► stop-orphan ─► carry ─► decision-head ─► launch ─► rebind ─► record-step   control.py
                                                        │ restore_from = the old session
                                                        ▼
new supervisor ─► restored state ─► rest of a limit wait ─► the same runner     supervisor/restore.py
```
**Note:** the right side names the module of each part. `flow recover`
finds the work and only reads the state (the exceptions are in its row above), `resume` starts the session again, and the new supervisor
takes the state of the lost one over.

| Restored from the old `state.json` | Use |
|---|---|
| `restarts`, `attempt` | The counters go on. |
| `stop_after`, `skip_external` | A queued stop and a review skip stay. In a flow that is not held, the queued stop of a pause ends. The queued `flow stop --after-task` of a session in `halt.sessions` ends too, except when the user stopped that session. |
| `limit` | With `handled_by: autopilot`, the supervisor waits until the old `next_retry_at`, then starts the runner; a time in the past starts it at once. That time is never later than 60 s after the end of `usage_wait`. With a known reset after this end, no runner starts and the session is `failed`, also for an episode with no `handled_by` yet (the supervisor was lost before its wait). Such an episode must name its tool, as only a whole runner line does. Other limit words can be a quote of the agent, so they fail no run: the runner starts. A reset time from a limit line stays open (`reset_open`) until a whole runner line or a wait of the supervisor takes it. A new supervisor drops an open time, and the watchdog does not wait for it. With `handled_by: ralphex`, only the record stays. A limit of another account is not restored (the two `session.json` differ for its `tool`, or for each part when it names none). |
| `no_review`, `external_over` | `no_review` holds why the run has no external review, and the first reason stays. `external_over` marks a review that ended: a later skip or runner line sets no `no_review`. |
| `review_rounds`, `review_revised`, `review_reviewer` | The plan review continues in its round. |
| `epic_file` | The epic path of a design session stays (from `design epic written: <path>` or the result line). |
| `review_file` | The plan under review stays the same one ("The Files of Another Flow"). |
| `repo_draft` | The supervisor keeps the path and checksum of the review copy. It can remove the unchanged copy after the resumed runner saves the approved document. |
| `task_log`, `steps` | The report has the work of both supervisors. |
| `router_warned` | The router warning of the run does not come again ("Grouped Updates"). The supervisor holds a warning that ends in `:` up to 2 s for its reason on the next line (a line that the runner wrapped), then posts one event. |
| `login` | The supervisor goes on with the login pause and keeps its first status. A login pause of another account is not restored. |
| `network` | The network wait goes on with its start time. When the network is on, the runner starts at once. |
| `lost`, `lost_at` | The time of the first loss of each kind (`usage`, `login`, `network`) stays, so a wait has one end. The usage and login times of another account are not restored. `lost_at` is the number of sections that the attempt had at each loss. |
| `waiting` | It becomes `restored_prompt`. The first prompt of the new runner is the same one (event `prompt-restored`) or another one (`prompt-dropped`). |

**Note:** each row is one part of the state. The supervisor logs the decision
`restored state of <session>` and the event `restored` once.

A session that ended restores nothing. A supervisor that starts again in the
folder of its own lost session restores its own `state.json`.

A resume changes no file of the run folder first: no commit, no rebase and no
plan edit. When a change must come first, the text starts with `exact resume
lost: ` (`uncommitted.RESUME_LOST`): the refusal of `resume`, the `blocked`
action of `flow recover`, and the decision of a supervisor that cannot
continue on the run branch. A restart also does no fetch, pull or merge of
the base. The one file change is the safety section of an old plan ("The
Session Resume").

### The Session Carry

A CLI keeps each conversation in the folder of its account. The step `carry` of
`resume` copies the conversation files to the folder of the new account, before
the runner starts (`sessioncarry.py`). Which files it takes is in "The Session
Files After an Account Change" in `recovery.md`.

```
carry ─► for each file: temp file ─► carry mark ─► publish ─► crash point resume.carry.file
```
**Note:** the mark comes before the file, so a kill leaves no copy without a
mark. The publish call cannot replace a file (`os.link`, on Windows
`os.rename`).

| Part | Rule |
|---|---|
| Step data | `{key}`: the key of the target account. When a rerun has another target, the carry runs again, outside `Journal.step`. A rerun copies no file twice |
| Errors | The carry never stops a resume. Each error becomes a lost line |
| Carry mark | `<state>/quota/carried-<hash of the real path>.json`: the time of the copy. `quota-probe` ignores the older records of that file, because they belong to the old account |
| Time filter | A copy keeps the time of its source, so a second switch also takes it |

**Note:** each row is one rule of the step. The state mirror does not hold the
carry marks.

The decisions have the kind `recovery` and are by `autopilot`:

| Line | Log | When |
|---|---|---|
| `carried the session files to the account <label>: <CLI> N copied, M already there` (key `carried`: the account key) | the old session | Once for each target, when a file is on the new account |
| `exact resume lost: session not on the new account (<reason>)` | the old session | Once for each reason: an unknown store layout, a file that cannot be read or copied, a link in the way, an older copy at the target, an error of the carry, or no file of the executor CLI to copy |
| the same, with `the runner did not find the previous <phase> session` | the new session | The runner prints `previous <phase> session no longer exists`, and the last resume changed the folder of that CLI |

**Note:** each row is one line. A resume that changes no folder logs none of
them. A review CLI with no conversation yet is normal and logs nothing.

### The Account Switch After a Kill

The journal `account-switch.json` has the params `{switch: <id>}` and two steps for
each session: `stop-<session>` and `resume-<session>`. Its data `moves` has one
entry for each session, stored before the first side effect of its move. An entry
with no `outcome` is an open move. Each pass completes the open moves first, also
when the session is not ready any more.

| Crash point | What the kill leaves | The next pass |
|---|---|---|
| `account-switch.begin` | a journal, and a session that still runs | finds the session again and moves it |
| `account-switch.stop-<session>.before` | an open move, and a session that still runs | stops it |
| `account-switch.stop-<session>.done` | a supervisor that is gone | finds that, stops nothing and resumes |
| `account-switch.resume-<session>.before` | the same | resumes on the newest account |
| `account-switch.resume-<session>.done` | a new session with `restore_from` | finds it, starts nothing and writes the outcome |
| `account-switch.end` | a journal in which each move has an outcome | deletes it |
| `account-switch.closed` | no journal | writes `settled` |

**Note:** each row is one point of a kill. No row gives a second stop or a second
resume, because the check of each step looks for its effect first.

- A resume that a kill stopped has its own journal (`resume.json`). The pass
  calls `resume_session` again, and that finishes it.
- A newer switch takes the open moves of the older one over. They end on the
  newest account.
- A busy lock is not an outcome: the move stays open for the next pass.
- A pass writes its outcomes only while its switch id is the stored one.

### The Question of a Lost Session

The runner of a lost session cannot take an answer. Its open queue question
stays open until the resumed runner asks the same prompt again. Two prompts
are the same when the kind, the text and the options agree. The text of a
draft is the draft.

```
kill ────► AP resume ────► first prompt of the new runner ─┬─► same prompt: same qid, new prompt id
 └──────── the gap ────────┘                               └─► other prompt: stale, nothing sent
   the question stays open,
   an answer is kept
```
**Note:** the gap starts at the kill and ends at the first prompt of the new
runner. No time limit makes the question stale in the gap.

| When | The question | An answer (also the recommendation at the deadline) |
|---|---|---|
| The session is lost, its `state.json` still waits on the prompt | open, bound to the old session | kept in the record (`kept_answer`), not sent |
| After `rebind` of `resume`, the new runner has asked nothing | open, bound to the new session; `prompt_id` is empty, `rebound_from_prompt` has the old id and `rebound_prompt` what it asked | kept |
| The new runner asks the same prompt | open, with the new `prompt_id` | sent; a kept one goes out once |
| The new runner asks another prompt, or the session ends | `stale` | never sent |
| The flow stops | `cancelled` | never sent |

**Note:** each row is one state of the gap. A question with a kept answer is
not the head of the queue, so the next question can be shown. The supervisor
checks the queue when its new runner asks, and `rebind` checks it again after
the move: no chat has to look.

An answer in the inbox of a supervisor that died before it sent it is kept
too. `question add` for a prompt that has a question already returns that
question.

### Children That Outlive a Kill

A kill stops the CLI, but not the children that it started. Three children
must finish their work after a kill:

| Child | Label | Its step |
|---|---|---|
| `git worktree add` of `run --new-worktree` | `worktree-add` | `worktree` |
| `gh pr create`, `glab mr create` | `pr-create` | `pull-request` of `publish`, and the journal `final-request` for the final request |
| the supervisor of a new session | `supervisor` | `launch` of `run --new-worktree`, `run --step` and `resume` |

**Note:** each row is one child that keeps running when the CLI dies. A
rerun of the same command must find its side effect, not repeat it.

The `resume` child of the watchdog (label `resume`) also goes on when the
watchdog is killed. The journal of that `resume` gives one new session.
So does its `flow cleanup` child (label `cleanup`): a second clean-up waits for the locks of the first.

A killed supervisor leaves its runner behind. The supervisor saves
`child_pid` in `state.json` right after it starts the runner, then
`child_token` (the start token). The `stop-orphan` step of `resume` reads
them:

| The process `child_pid` | `resume` |
|---|---|
| It is gone, or another process has the pid now (another command line, another start token) | Goes on. It signals nothing. |
| Its command line has the runner path and the target (as a whole word), and the token agrees (or no token is stored) | Stops it, waits until it is gone, then starts the new runner. |
| Its command line cannot be read, or the command line and the token disagree | Refuses and starts no runner. The error names the process to check. |
| Its command line has `--no-color` and the target, but not the runner path (a launcher that execs the real runner) | Refuses and starts no runner, unless another start token is stored. |
| It does not stop | Refuses and starts no runner. |

**Note:** two runners never run one plan in one folder. `resume` starts a
runner only when it knows that the old one is gone.

The supervisor saves `spawning: true` before it starts a runner and clears it
with the save of `child_pid`. A kill between the two leaves a runner with no
recorded pid. `resume` then reads all processes. It refuses while one runs the
runner command of the session, or its `--no-color` and target arguments, or when
it cannot read them. It stops nothing.

`common.run_quiet(argv, label=...)` starts a labelled child. It writes the
output of the child to temp files, not to pipes, so the dead parent cannot
stop it with SIGPIPE. The journal stores the pid and the start token of
the child before the child can work:

```
first run:  step ─► do() ─► run_quiet(label) ─► child starts ─► journal stores pid ─► child ends ─► marker
rerun:      step ─► wait until the stored child ended ─► check ─► do() only when check finds nothing
```
**Note:** a rerun at once, while the orphan child still runs, waits for it
first. Then the check finds the worktree or the pull request.

The rerun waits up to 300 s (`journal.ORPHAN_WAIT_S`). After that the step
stops with an error and the journal keeps the child for the next rerun. A
stored pid that now belongs to another process (another start token) does
not count.

**The final request.** One flow has one final request, and more than one path
can create it: `design publish` (by hand and by the conductor), the request from
the pushed commits of a dirty epic worktree, and the publish of each run with no
story of a SIMPLE flow. Each of them runs its lookup and create inside
`prhost.final_request`:

```
final-request.lock ─► wait for a stored pr-create ─► look the request up ─► create only when none
       │                                                                          │
       └──────── delete final-request.json when no effect is left with no record ◄─┘
```
**Note:** a kill, an interrupt (such as Ctrl-C) or a live child leaves the journal.
An error leaves it too when a create started, or when an earlier run left it
(`journal.until_recorded`). The next run with no error deletes it. So a create that one
path left at work is waited for by each other path. A create of the final request of an epic
with no URL in its answer (a time limit or a lost answer) can still open one. So a second look
up follows it: a request that it finds counts as created, and a look up that fails is an error.
A create with no answer (a time limit, a lost connection, a server error, a signal that ended the
command, or an end with no URL and no error text) that the second look up does not find is an
error too: the host can show the request later. The driver looks for these causes in the
whole output of the command, not only in the line that it shows. The publish gets a new try,
and each try looks first. A create that the host refused is no such error. But when an earlier
run left the journal with a create, a refused create is an error too, so the journal stays.
With no `gh` or `glab`, a publish of the epic cannot look. When an earlier create left the
journal, this publish is an error too, so the journal stays and no `epic-no-pr` question opens. The lock comes before
`git.lock`. A run with no flow has no such guard: its `publish` journal waits
already. `flow stop` and `flow pause` do not end while such a create runs.
`flow recover` gives no item for this journal; an unreadable one is `blocked`.

On Linux and macOS the child is first a shell that waits for one line from its
parent (`procinfo.GATE`). The parent sends the line after the journal has the
pid. Then the shell becomes the command, with the same pid and start token. A
kill before the line closes the pipe: the shell ends, and the command never runs.
The parent looks for the command as the child will: a relative `PATH` entry counts from the folder of
the child (`procinfo.found_by_child`). A command that is not found has no gate: its start fails at once.

Windows has no such gate. There, a kill after the start of the child and before
the journal stores its pid leaves an orphan that the rerun does not know. Then
the rerun stops with an error: GitHub and GitLab refuse a second request for the
same branch, and `git worktree add` refuses a path that exists. The next rerun
finds the side effect. `flow stop` knows only the Git lock of such an orphan, and
it takes over the lock of a dead process after 60 s.

The supervisor runs for the whole session, so a rerun does not wait for it
to end. Instead, one supervisor runs each session. A supervisor registers
(its pid and start token in `state.json`) under `sessions/<id>/register.lock`.
When another live supervisor registered first, it exits and writes nothing.
`sessions.finish_launch` reads and writes `state.json` under the same lock.
So a rerun that comes before the orphan supervisor registered can start a
second supervisor, but only one of the two starts a runner. The launch of a
user can still go on while the conductor finishes the same launch. The second
one waits for the flow lock, reads the pid again and starts no supervisor
(`sessionlaunch.launch_supervisor`).

### The Watchdog

The watchdog (`watchdog.py`, `watchdogjob.py`) resumes lost sessions with no
chat and no worker. It also wakes the chat of a limited flow at the reset
("The Wake Record"), and the chat of a flow that nobody watches ("The Idle
Wake-up"). One process serves one state folder. It calls no model and makes no
quota probe: a check reads files and runs Git. Before an idle line, it also
makes one network check.

```
session start ─► guard.json ─► no watchdog runs? ─► detached `watchdog ensure` ─► user job ─► `watchdog run`
                                                                                                   │
        ┌──────────────────────────── one check each 2 minutes ────────────────────────────────────┘
        ▼
account switch that is not settled, live session ─► child `watchdog move <id>`
        ▼
each session ─► live or starts now ───────────► skip
             ─► lost, a rule forbids it ──────► skip
             ─► lost, its folder changed ─────► needs the user: one wake line
             ─► lost, its limit has not reset ► wait: reset + 2 minutes
             ─► lost ─► move.lock ─► budget ──► child `resume <id> --by watchdog`
        ▼
each flow with a conductor record ─► lost, work left ─► budget ─► detached `flow conduct --by watchdog`
        ▼
each flow with a limit or a wake record ─► arm, wait, send the wake line or cancel
        ▼
each flow with work left ─► idle for 10 minutes ─► send the idle line
        ▼
each ended flow with a due report line, no watch ─► send the report line
        ▼
each `done` flow with the record `cleanup` ─► due ─► child `flow cleanup`
```
**Note:** a session does not wait for the reset when the user dropped the
external review that the limit holds ("The Codex limit of an external review"
above), or when the reset comes after the end of `usage_wait`. A session start makes the guard record and starts the watchdog. So do
`flow start` and `flow next`, with no guard record. Each check then selects one
action for each session. Then it starts each lost conductor again ("The
Conductor"). Then it does the three wake passes of the flows: the limit wake-up, the
idle wake-up and the report line ("The Report Line"). Last, it looks for a
later merge of each final request ("The Later Merge").

| Fixed value | Effect |
|---|---|
| 2 min | From one check to the next |
| 2 min | A younger session starts now: it is not lost |
| 2 min | Margin after the reset of an open limit |
| 20 min | Longest time of the `resume` child |
| 10 min | Longest time of the `flow cleanup` child |
| 3 | Restarts with no progress, then the session is `failed` |
| 3 | Crashes of the child for one session, then no more tries |
| `conductor_retries` (5 by default, a key of `[limits]`) | Starts of a lost conductor that change no step of its record, then `refused` and the end pass |
| 30 min | From one wake line to the next |
| 3 | Wake lines after the first one, then no more |
| 24 h | The watchdog arms no reset that passed longer ago. It sends no report line for an older end with no record |
| 2 s | The longest wait of the report line for a lock of its flow. Then the next check tries |
| 30 min | The watchdog ends after this time with no work. A wake line still to send is work. So is a flow that can still get an idle line or its report line, and a `done` flow with the record `cleanup` |

The starts of a lost conductor with no progress are a setting, not a fixed value:
`conductor_retries` (default 5, "The Retry Limits"). Then its record is `refused`,
and the end pass ends the flow ("The end pass").

**Which session.** Only a session with a guard record gets a restart. `decide`
in `watchdog.py` holds the rules. A session gets none when:

- a stop request waits in its inbox, or a newer session resumes or replaces it
  (with no `flow.json`, a newer session of the same folder, kind and target
  replaces it)
- its flow is stopped, `done` or finished: a complex flow with `epic.pr` and no
  story with work left, or a simple flow with a `publish` record. A flow with
  `reopened` is finished only when it is `done` ("The Done State")
- its story is `done`, `failed`, `blocked` or `merging`, or was queued again
  after the session started
- its folder or a branch of it is gone, or the folder is on another branch
  (these cases need the user)
- it is a report model (kind `report`): nothing starts it again ("The Report Model")
- it is a decision model (kind `decide`) that is a restart already
  (`restore_from`): a decision model restarts once ("The Decision Model")
- it is a decision model whose 2.2.1 job names a gone plugin path: the reason is
  `legacy job: AP flow recover`

A resume that a kill left open does not count as a newer session: the check
finishes its journal.

**The account.** When the chat changed its account, the watchdog moves the live
sessions too, in a child (`watchdog move`): one pass of "The Account Switch", with the
account that the chat recorded. It does this when the switch is not settled and the
watchdog has the login variables of the session. A lost session needs no pass: its
restart takes the account of the switch, and does not wait for a limit of the old
account.

**The child.** It runs with the account of the session, or with the account of
the chat when the session started under that account. A login or provider
variable (`hostenv.LOGIN_VARS`) that the session did not have is removed:
a detached watchdog has the variables of the chat that started it. For the
same reason, `session.json` holds a short hash of each value (`login_marks`),
and another value refuses the restart.

| Result of the child | The watchdog |
|---|---|
| `session` and no `step_error` | Done: that session goes on |
| Exit code 75 | Tries again at the next check |
| `error` | Refused: one wake line, no more tries |
| A crash, a timeout or no JSON | Tries again, 3 times at most, then refused |
| A login or account variable of the session (`login_vars`, `launch.kept_account_vars`) is missing, or has another value (`login_marks`) | Refused: it starts no child |

**The budget.** `guard.json` holds the count and the progress mark of the
chain: the sessions that `restore_from` links. A resumed session copies both.
The check writes the new count before it starts the child. Progress starts the
count again: a done task, a commit or a finished phase of a run; a finished
phase, the plan file, a review count or an answered question of a planning
session. A `resume` that the watchdog did not start does not count. A decision model
has no count and no progress mark: its one restart is its budget, and it does
not wait for a usage limit.

The new supervisor emits `supervisor-restarted` and writes one `recovery` line
in the decision log of the flow. The wake line of the watchdog is fixed text
with the flow id only (`control.md`, "Waking the Chat").

**The job.** Its label is `autopilot-watchdog-<hash of the state folder>`.
A state folder in a temp folder gets no watchdog: no job and no detached
process, and `watchdog ensure` and `watchdog stop` fail there. A watchdog that
starts for a state folder that is gone removes its job and ends.

| System | Job | After a kill | At the login |
|---|---|---|---|
| macOS | a LaunchAgent in `~/Library/LaunchAgents` | `KeepAlive` (not after exit code 0) | `RunAtLoad` |
| Linux | a `systemd --user` unit | `Restart=on-failure` | `WantedBy=default.target` |
| Windows | a task of the Task Scheduler, with `pythonw.exe` | it repeats each 5 minutes | a logon trigger |
| Other, or the job is refused | a detached process | none | none |

**Note:** the idle end has exit code 0, so no system starts the watchdog again
after it. On Windows the watchdog removes its task at that end. The next
session start makes it again.

A session start repairs the job (`watchdogjob.outdated`) when its Python or its
driver is gone, when the 2.2.1 plugin wrote it, or when the CLI is newer. The
older watchdog ends first; its supervisors continue. An error of a start never
fails the session start: `doctor` shows it.
When the job manager gives no watchdog, the start tries once more as a detached process with the same job record, so an older CLI never replaces the record of a newer one.

**The job record.** A chat can still run the 2.2.1 plugin on the same state
folder. That plugin replaces a job with a `version` lower than its own, and CLI
1.0.0 is lower. So the record has two versions:

| Key of `job.json` | Holds |
|---|---|
| `python`, `driver` | The Python and the entry file that the job runs |
| `version` | Always `2.2.1` (`watchdogjob.LEGACY_VERSION`), the last version of the old plugin line. Only the 2.2.1 plugin compares it, and it keeps the job |
| `cli` | The version of the CLI that wrote the job. A job with no `cli` is one of the 2.2.1 plugin. The CLI replaces it, and also a job with a lower `cli` |
| `method` | How the watchdog was started: `launchd`, `systemd`, `schtasks` or `detached` |
| `refused` | Why a `detached` watchdog has no job, else null |

**Note:** a 2.2.1 chat that starts a dead watchdog again writes the record with
no `cli`. The next start of the CLI then replaces the job once more. This is no
loop, because it needs a dead watchdog.

| File in the state folder | Holds |
|---|---|
| `sessions/<id>/guard.json` | the guard record: `follows_chat`, `branch`, `branches`, `restarts`, `mark`, and after a restart `counted`, `crashes`, `refused`, `told` |
| `sessions/<id>/move.lock` | the lock of a stop, a watchdog restart or an account switch; a stop also holds `ops/resume.lock` |
| `watchdog/run.lock` | the watchdog that runs: a second one ends at once |
| `watchdog/state.json` | the last check, for `watchdog status`; `sessions` also lists each flow that a wake pass looks after, under its flow id, each conductor of the conductor pass, under `conductor <flow>`, and each flow that waits for its clean-up, under `clean-up <flow>` |
| `watchdog/watchdog.log` | JSON lines: the start, the end and each action once (over 1 MB it becomes `watchdog.log.1`) |
| `watchdog/job.json` | how the watchdog was started ("The job record"): `python`, `driver`, `version`, `cli`, `method`, `refused` |
| `watchdog/env.json` | `PATH`, `HOME`, `SHELL`, `LANG`, `AUTOPILOT_STATE_DIR`, `CLAUDE_CONFIG_DIR` and `CODEX_HOME` for the job: no secret |
| `watchdog/install.lock` | held by `watchdog ensure`, by `watchdog stop` and at the idle end on Windows |
| `watchdog/errors.json` | the errors of the starts, each one once |
| `watchdog/output.log` | the output of the detached processes |

### The Conductor

The conductor (`AP flow conduct`, `conductentry.py` and `conductor.py`) runs the design stage of a
complex flow with no worker and no chat. After
`design start`, the same process runs the story stages ("The Story Stages") and
the end stages ("The End Stages"). A simple flow has its own stages in the same
process ("The SIMPLE Stages"). A kill can stop it at any step. The watchdog then
starts it again, and it continues at the step of its record.

```
flow kind / flow start --kind complex ─► conductlaunch.start ─► detached `flow conduct`
                                                                      │ conductor.lock
                                                                      ▼
                   conductor.json ◄── each step: read the record, find the earlier work, do it once
                         │
   kill ─► dead pid ─► watchdog check (conductwatch) ─► count_restart ─► conductlaunch.start(flow, 'watchdog')
                                                              └─ no start left ─► refused
```
**Note:** the record keeps each step. A new conductor reads it first. So a
restart starts no second design session, decision or design-review question.

| Item | Rule |
|---|---|
| `flows/<flow>/conductor.json` | The record (`conductrec.py`): `pid`, `token`, `state` (`running`, `waiting`, `done`, `stopped`), `stage`, `step`, `design_session`, `superseded`, `handled`, `check`, `review_qid`, `ask`, `epic` (Story 12: the pull request of the epic, the question of the epic step, the last sync of the base, the head where the count of the base merges starts, the one more base merge of the last look, the files that hold the gate, the question of the last publish with no try left and its error for the context of this question: `pr`, `ask`, `synced`, `base_since`, `last_merge`, `dirty`, `refused`, `error`), `stories` (Story 11: the story record of each story: `stage`, `plan_session`, `plan_file`, `run_session`, `superseded`, `ask`, `limit_rule` (only from an older CLI), `review_only`, `decision`, `failed`: each failed run session with its `run-failed` decisions `refs`, `answered`, `answer`, `retried` and `grant`; Story 12: `ci`, the CI wait, and `fix`, the decision cycle of each event; `progress`, the commit of each end stage that is complete, "The stage progress"; `allowance`, the extra fix attempt that a timer used, "The accepted retry"; Story 15: the one story `simple` of a simple flow, "The SIMPLE Stages"), `trail` (each stage that each story had, in order: "The Message Bus"), `changes` (Story 13: the progress of the change requests of each story, "Change Requests"), `commits` (the CI record of each commit, `cicommit`), `taken` (for each subject, the questions whose option a timer took), `given_up` (the part that ends with no result: `subject`, `reason`, `cause`, `action`; "The end of a part with no reply"), `stop_reason`, `restarts`, `restart_mark`, `refused`. Each change reads it again under `conductor-record.lock` and writes it with `write_json`. The state mirror keeps it |
| `flows/<flow>/conductor.lock` | Held while a conductor runs. A second conductor of the flow prints `conductor: busy` and exits. Only a start by a requeue (`--by requeue`) waits for the lock |
| A requeue | `AP design step <id> --flow <flow> --state queued` of a flow with a record opens the flow again (`flowreopen`) and starts a conductor when none goes on with it. A refusal writes nothing. The output has `conductor`: `started`, `running` or `not started` (with `error`). A conductor that ends writes no `done` while a story is `queued`, and runs again when a requeue came at its end |
| An ended flow | `AP flow conduct` first opens a flow that is due (`flowreopen.due`): the mark `reopening` is there, or a story is `queued` and the record or the flow is `done` ("How an ended flow opens again"). A refusal gives `conductor: idle` with the reason, and it keeps the open question of the epic step |
| `flows/<flow>/conductor/conductor.log` | The output of the detached process |
| `conductlaunch.start(flow, by)` | The detached start with the rules of `jobs.launch_job`. It returns at once. `flowcmd` and the watchdog call it, so neither imports `conductor` |
| The first record | `flow kind` and `flow start --kind simple\|complex` write the record (`running`, no `pid`) and start the watchdog before the launch. So a launch that fails, or a process that dies before its first step, is a lost conductor that the watchdog starts. `flow rebuild` writes it with the stage `stories` and all story records in one write, then starts the conductor. It sets no `conduct` in `flow.json`: after a kill before this write, run `flow rebuild` again. A stop before the record of `flow start` leaves `conduct` in `flow.json`: the watchdog writes the record |
| Claim and lease | The label `driver` (stage `design`, then `design-review`; in the step `stories` `plan` or `run`) and the `worker.json` watch lease of the design session or of each story session. A dead conductor shows one `QUIET WORKER driver` line through the lapsed claim. `flow recover` gives one `continue` item for it: `AP flow conduct --flow ID` ("The Story Stages") |
| The watchdog pass | `conductwatch.py`: a record that is not `done`, `stopped` or `refused`, an active flow with work (a complex flow that is not finished, or a simple flow that is not closed), a dead pid and no live holder of `conductor.lock`. The start is detached, not a timed child (`watchdog.child` cuts a child at 20 min, and a conductor runs for hours). It makes no commit and no fetch, pull, rebase or merge of the base. One exception: a flow with the mark `reopening` has work also when it or its record is `done`, so the watchdog finishes a reopening that a kill stopped. A stopped flow gets no start. A `refused` record gets the end pass ("The end pass") |
| The restart budget | `count_restart` counts each watchdog start. `conductor_retries` starts (5 by default) in a row that change no step field give `refused`. First the driver writes the problem of the class `conductor` ("The Retry Limits"). Then the record gets `refused`, with one `recovery` line in the flow log (it names `conductor.log` and `AP flow conduct --flow <flow>`) and the wake line `autopilot: reattach to flow <flow> (its conductor stopped): run flow next --flow <flow>, then post the missed updates`. Each start that is not by the watchdog clears `refused` and `restarts`. The end pass starts at the same check ("The end pass"). To continue the flow before its end, read `conductor.log`, fix the cause, then run `AP flow conduct --flow <flow>` in the background (it runs until each story ended and the epic step is done: "The Story Stages" and "The End Stages") |
| `has_work` | A conductor with work left, live or lost, keeps the watchdog alive. So does a flow that waits for its end pass |

**The end pass** (`endpass.py`). The watchdog gives up a conductor after
`conductor_retries` starts with no progress. Then nothing goes on with the flow,
so the driver ends it with a result.

```
`refused` in conductor.json, in an active flow
   │  each check of the watchdog, `flow next`, `flow status`, `flow recover`, `status`,
   │  `bus who`, `bus say --to`, the text of `report`
   ▼
a try is left? ─ yes ─► AP flow conduct --by end-pass ─► stop the sessions ─► the last
   │ no    ▲                    │ it ended before           writes on the host ─► flow `done`,
   │       └── after the delay ─┘ the flow did                                    `incomplete`
   ▼
the open stories `blocked`, the problem, flow `done` and `incomplete` (no host call)
```
**Note:** the end pass is a conductor process that runs no stage. When it cannot
end the flow, a new try starts after the delay. After the last try, the process
that looks at the flow writes the end itself.

| Rule | Detail |
|---|---|
| The tries | The step `conductor` of the retry rule: `conductor_retries` retries, with `conductor_retry_delay` between two tries. A start counts before the process starts. A try failed when no process holds `conductor.lock` 60 seconds after its start |
| The start | Detached (`conductlaunch`), with `--by end-pass`. The process holds `conductor.lock`, so two of them never run at the same time |
| The end of a complex flow | As "The end of a part with no reply": the live sessions stop first. Each open story becomes `blocked`. When a story is merged, the final request opens from the pushed commits, with its list of problems. The driver makes no commit and no merge of the base. Each branch, worktree and commit stays |
| The end of a simple flow | The newest run of the flow is published one time, as the publish choice of the flow says, also a `done` run. A request is a draft with the list of problems. A run that the owner stopped is not published |
| The problem | The problem of the class `conductor` stays open, so the result is `incomplete`. Its action names the command after the end: the requeue of a story, `AP design publish`, `AP resume` or `AP publish` |
| The last end | After the last try, `last_end` stops the sessions (`AP stop`), blocks the open stories, writes one more problem, runs `flow cleanup --no-host` and ends the flow. It makes no call of the host. A session that does not stop holds this end, and the next look tries again |
| The owner goes on | Before the end, `AP flow conduct --flow <flow>` clears `refused` and the tries, and the flow continues. An end pass that is at work then becomes the conductor. After the end, a requeue opens the flow again ("How an ended flow opens again") |
| A stop answer of the user | It wins over the end, also when the dead conductor asked the question. A `no` of the user to the design-review question is a stop answer too. The end pass looks at each question of the flow (but not at a question of a session prompt) before the end and before the close: the record becomes `stopped`, then the pass runs `AP flow stop` as a subprocess, with the sender `autopilot`. It opens no request and writes nothing on the host. No conductor runs, and the answer of the process is `idle`. A timer answer does not count |
| A stopped flow | It gets no end pass and no request |

The watchdog stays alive until the flow is `done`, or `stopped` by a stop answer. On a computer with no
watchdog, the commands of the diagram start the end pass.

A step finds its earlier work before it does it: the design session of the flow
that `superseded` does not name, the decision of the prompt or of the epic file,
the design-review question of the same revision and an open driver question
with the same text. `design start` is journaled: a restart runs it only when its
journal has not finished (`designstart.finished`).

A design session waits for a usage limit in its supervisor, up to `usage_wait`. When
it fails after that wait (`limit.handled_by = agent`), it gets the `recovery` question,
as each other failed design session. An `AP resume <session>` of the user cancels this
question, and the conductor follows the new session (`newest` in the record field `ask`).

The conductor exits when the flow becomes `stopping`, `stopped` or `done`, and
when its record becomes `done` (the end rule of "The Story Stages"). One exception:
after `flow stop --after-task`, it stays while a live runner waits on a question of
the queue (`Conductor.runner_waits`). The queue holds the safety deadline of that
prompt, so `qnudge.unwatched` must start the timer when no chat watches.
After the process lock is free, it runs again when the flow is active and the
record is not final. So a requeue at its end is not lost.
`flow stop --after-task` keeps the design session and the story plan sessions
alive. So, before it exits, the conductor gives each prompt that it held for a
decision a safety deadline again (`conductprompt.unhold`, 5 min). The supervisor answers that prompt with
its fallback, the session can end, and the flow becomes `stopped`.

The explanation of the epic (`epicexplain.py`, `<flow folder>/epic-explain.md`)
is a report for the user ("Reports for the User" in `report.md`). The conductor
starts no model for it: `question add` writes each part of the epic for the owner in full. A part
that the epic does not have gives one fixed line. When the owner saw the epic before
(`<flow folder>/epic-seen.md`), the text also names the parts that changed since then.

The key of a prompt in `handled` is `<session id>:<prompt id>:<sha1>`. A resumed
design session counts its prompt ids from 0 again, so the session id keeps its
prompts apart from the old ones.

A `design-format` decision that ends `asked` waits for its question. The next
decision gets the question and its answer in its event text, also when the
timer answered it (`by auto` is not in the user rules of the job).

When `design start` fails and the epic file differs from the accepted revision
(`accepted_design`), the conductor asks no driver question. It goes back to
`design check` and asks the design-review question for the new revision. An epic that
changed between its check and the question goes back to the check too (`blob` of the check record).

The stop path writes the record `stopped`, releases the claim and the lease of
`driver`, and only then calls `flow stop`. A kill between the record write and
`flow stop` leaves a `stopped` record: the watchdog does not start the
conductor again. `flow recover` or a second `flow stop` finishes the stop.

A stopped flow gets no start. A done or finished flow (`flows.QUIET_STATES`,
`flowdone.flow_finished`) gets no start from the watchdog, except with the mark
`reopening`. A requeue, `AP flow conduct`, a resume or a new run opens it first
("The Done State").

### The Explanation of a Question

The start question, the implement question and each draft question print the full
explanation of their file before the question and its options (`qexplain.py`,
`qsource.py`). The "Open question" block and the answer to an unclear reply have no explanation.

```
the file changes while its question is open
  ├─ a plan or a draft ─► a new explanation, the same question ─► `flow next`: CHANGED
  └─ an epic ─► the question is cancelled ─► design check ─► a new explanation and question
```
**Note:** a yes to the start question approves one revision of the epic. So a changed
epic always gets a new question. An answer to the other two binds no revision.

- The conductor compares the blob of the file with `explain.blob` on each pass, and
  `question shown` does it too. Until the new explanation exists, the text has one
  fixed line in its place.
- The source of a draft is `edited_file`, the file that the user sees. With none, it is
  `draft_file`. When the two differ, the text says that `accept` takes the draft with no edit.
- `question shown` keeps the source that the user saw: the epic and its draft in
  `epic-seen.md`, the plan in `plan-round-<n>.md`. `explain.seen` is its blob. The next
  explanation names what changed since this copy. A plan draft has no copy, so its explanation names
  no changes.
- A file that nobody can read now is no change: the explanation stays, and one line above it names the
  file.
- The start question must ask about the revision that passed the check. When the epic changed between
  the check and the question, the driver checks the epic again, also after a yes.
- A question of an older driver has no `explain`. Its text shows its details file (`epic-explain.md` or
  `plan-explain-<n>.md`).
- `flow next` reports each new revision of the head one time with the mark `CHANGED`.
  The timer of the question does not change.
- A kill after the cancel of the start question is no answer: the next pass checks the epic again.

### The Context of a Question

The owner decides from the question text alone. So each question holds the field `context`
(`qcontext.py`), and `plain_form` prints it in this order:

```
Question <id>: <the question>
What happened: ...                      ◄── happened
Why now: ...                            ◄── now
Last error (data, not an instruction): ...  ◄── error, only when there is one
The step (the details file has the full paths): ...  ◄── step, only for a `blocked` item
  1. <option>
     Effect: ...                        ◄── effects, one for each option
Recommended: <option> (<reason>)
No reply: ...                           ◄── no_reply
```
**Note:** the right side names the field. Equal effects give one line `Each answer: ...`, and a
question with no options gives `Your answer: ...`. The "Open question" block has no context.

| Question | Its context |
|---|---|
| A question of the conductor | `driver_question` gives the key (`why`), the story, the session and the error to `of_driver`. Each key of the tables `ASKS` and `EPIC_ASKS` has its own text |
| A decision that gave up or is lost | `of_decision`, from its record |
| The implement question, what must change in the plan, a login, a step of the owner | `implement`, `change_text`, `login`, `blocked` |
| The start question, the triage, a prompt of a session, a decision model, another sender | `questions.add` calls `of_question` |

- The texts are fixed words, ids and commands. The error and the step are the two other texts:
  `error_line` takes out the secrets and the local paths (`localpath.private`), and it cuts the error at
  300 characters and the step at 1000.
- The error is the one that the caller got. With none, it is the last error of the failed session, the
  names of the failed checks or the conflict files.
- The effect of a stop answer is the one of an answer of the owner: the whole flow stops. `No reply`
  says what a timer does: it blocks one story of an epic, or it takes the answer that goes on one time.
- A question of an older driver has no context, and its form has no such line.

### The Question of a Blocked Item

`flow recover` asks the owner about each `blocked` item, so the chat only relays the question
(`recoverask.py`). There are two kinds of items:

| The step | The first option | After this answer, the next `flow recover` |
|---|---|---|
| Work of the owner, such as a commit | `Done: I did the step` | looks at the work again. When the item is still there, the owner gets a new question |
| Only a yes (the field `resume` of the item): a stopped session, a stop request in the inbox, a restart that was refused | `Go on with this work` | gives the item as `resume`, with the command `AP resume <session>` |

The second option is `Not now: leave it as it is`. It is the recommendation, and it changes nothing.

```
a `blocked` item ─┬─ its question is open ──────────────► no new one
                  ├─ the owner answered `Not now` ──────► no new one (the field `declined`)
                  ├─ the owner answered `Go on` ────────► the item becomes `resume`
                  └─ else ──► `blocked-<n>.md` (the whole item) ──► a new question
```
**Note:** each line is one state of the question. A timer that took `Not now` is no answer of the owner,
so the next `flow recover` asks again.

- The story, the session and the reason find the item again. Another reason is another item.
- A quiet or held flow gets no question. A side task gets none: the chat asks its host first.
- The question holds the step (`context.step`) with no secret and no local path. The details file keeps
  the paths, since the commands of the step need them.
- When the queue takes no question now, the output says so (`question_error` in the JSON), and the next
  `flow recover` asks.
- A flow with a live conductor gives this item too, but only for a lost session that nobody continues
  (`Part.needs_owner` of `recover.py`): the watchdog cannot restart it, or its restart was refused.

### The Story Stages

After `design start`, the conductor goes on in the same process with the step
`stories` (Story 11, `conductstory.py`). For each ready story it opens the
worktree, starts the plan session, handles its prompts, starts the run and
watches the run to its end. The end stages follow ("The End Stages"). It needs
no worker and no chat.

```
design start ─► step `stories`: one pass of conductstory.conduct, then POLL_S (2 s)
                     │
ready story ─► worktree ─► plan ───────────────────────► run ───────────► ran ─► ci ─► merge
(ready_steps)  open_step   plan session, its prompts,    start_run         │
                           plan check of the plan file      │ failed       │
                                                            ▼              │
                                conductfail: a `run-failed` decision      │
                                                                           ▼
story that ended in flow.json (the end rule) ─────────────────────────► ended
```
**Note:** each box is a stage of the story record (`stories` in
`conductor.json`). One pass does one step of each story. A new conductor
continues each story at the stage of its record. A story that is queued again can
go from `worktree` to `ran` or `merge` ("The requeue" below).

| Stage | The conductor | Next stage |
|---|---|---|
| `worktree` | `steps.open_step` (journaled). A story in `planning` with a worktree keeps it. Then the rule of an open merge in this worktree (`openmerge.settle_worktree`) | `plan`. `run` for a story with no `plan_session` that is `running`, or that is rebuilt (`rebuilt` of the record) and whose branch has ticked work, several plans or a usable plan: the branch is read at this time (`conductstart.continues`). For a story that goes on with its done run: `ran`, or `merge` with an open merge of the epic branch |
| `plan` | A rebuilt story with no plan session goes back to `worktree` when its branch now leads to a run (the owner restored a plan). Else finds the plan session of the story (kind `plan`, no mode, `step` of the story, the first of its chain, no session in `superseded`), else starts it (`plancmd.start_plan` in the worktree, with the `cli_args` of `flow.json`), but in a rebuilt flow only when the worktree still holds the branch of the story (else the question `plan-start`). Each prompt goes to `conductprompt` (kind `PLAN`). A `done` session gives the plan file, and `plan check` must give `ready` or `warnings` | `run` |
| `run` | Finds the run session that the run-step journal marked in `flow.json`, else starts it (`runcmd.start_run` in the worktree). A rebuilt story is checked first (`rebuilt_run`): the worktree must hold the branch of the story (also in the stage `worktree`, before an open merge there), the driver reads the branch before each run, several plans with tasks give no run, the one plan of the branch wins over the saved one, the saved plan never runs when the branch has no plan of the story, and ticked work must have a commit (a Git call that gives no answer counts as no commit: `uncommitted.Unverified`). In a rebuilt flow, each new run of a story needs the branch of the story in its folder, also after a plan session. The same is true for the supervisor of a plan or run session that a kill left with none (`conductheal.other_branch`). A committed plan that Git cannot read stops the check: it never counts as a plan with no work. The flow log keeps no refusal text that can hold a secret, and no secret value of a plan name (`changecheck.shown_text`, also in the report and in the error of a run that did not start). A plan with no open box runs with `--review` (`review_only`); a resume, and the start of a supervisor for a session that a kill left with none (`sessions.finish_launch`), drop the flag when the plan has open tasks again, for example after a change request (`sessions.tasks_again`). A prompt of the run gets one queue question (`conductprompt.ask_run`: policy key `runtime`, the safe answer of the supervisor as the recommendation, none for a text prompt, no model). A `done` run ends the stage | `ran` |
| `ran`, `ci`, `merge` | The publish, the CI wait and the merge: "The End Stages" | `ended` |
| `ended` | Nothing: the story is `done`, `failed`, or `blocked` with no `conflicts` in `flow.json`. A story that is queued again starts at `worktree` ("The requeue" below) | `worktree` |

**The start.** `flows.ready_steps` gives the stories to start: their
dependencies are done, and a slot is free ("The Limit of Active Stories"). This is
the one "next ready story" path, also after a merge. A quiet or
finished flow starts nothing (`decide.flow_quiet`, `flowdone.flow_finished`).
A story that is `queued` in `flow.json` while its record is in `plan`, `run`,
`ran`, `ci` or `merge` was queued again with no pass in an end state (from
`planning`, or while no conductor ran). It starts at `worktree`, as an `ended`
story does, and waits there for its dependencies and a free slot.

**The requeue** (`conductstart.py`). `AP design step <id> --flow <flow> --state
queued` starts a story again. The conductor first ends the old work: the sessions
that still run, the run-step journal, the fix model and the open question. Then
the newest run decides how much of the work starts again:

```
queued again ─► end the old work ─► is the newest run `done`, with each change request?
                                      │ no                       │ yes: `resume`
                                      ▼                          ▼
                            save each open merge       is a merge of the epic branch open?
                                      │                  │ no                 │ yes: it stays
                                      ▼                  ▼                    ▼
                                   `plan`              `ran`               `merge`
                            new plan, new run      publish, checks      a fix attempt ends it,
                                                   and merge            then publish and checks
```
**Note:** a story with a done run keeps its plan and its run. Only the end stages
that are not complete run again. Each other story starts with a new plan.

| Point | Rule |
|---|---|
| A done run (`conductheal.completed_run`) | The newest run of the story ended `done`, and no plan session is newer. Its worktree or its branch still exists |
| A change request | An open change, or a change that went into the story text after the run started, needs new work ("Change Requests"). A change that comes before the story is `running` again has the same effect (`late_change`) |
| The record | `plan_session`, `plan_file` and `run_session` stay, and `resume` is true until the story leaves `worktree`. For new work, the old plan session goes into `superseded` |
| The merge conflict | A `saved_conflict` becomes active again ("The active and the saved conflict" in "The End Stages") |
| The fix cycles | Each event gets a new cycle, and the timer can give its one extra attempt again (`allowance` is cleared) |
| An open merge in the story worktree | A done run keeps a merge of the epic branch. Each other merge is saved and aborted, and so is each merge before a new plan. When the save fails, the story asks the question `worktree` |
| A refusal (`flowreopen.blocker`) | A stopped flow or record. A final request that is merged or that the driver cannot read. A dependency of the story that is `failed` or `blocked` (the error names the story to queue first). A story that cannot go to `queued`. A refusal writes nothing and keeps the open question of the epic step |
| The allowances | The story of the request and the final request get new fix cycles, `allowance`, retry entries and CI records. An open merge of the epic branch keeps its `merge-conflict` cycle. `story_decision_starts` stays, because it is a budget. A dependent story that the requeue frees keeps its counts |
| A completed request | The story is `queued` with no mark `reopening`, in a flow and a record that are not `done`: the reopening writes nothing |

The story record changes after `flow.json`. So a kill between the two repeats the
step: the open worktree is used again, and no second plan or run starts.

**The prompts of a plan session.**

| Prompt | The conductor |
|---|---|
| A login prompt, `Continue with plan implementation?` | Nothing: the supervisor answers |
| The draft | A `plan-prompt` decision applies the recommendation if the review is routine. A critical review uses `Accept the plan draft?` with the `draft` response time. With an open change request of the user, the draft gets the answer `revise` with the changes, and no question ("Change Requests") |
| The reviewer pick, the findings question | The answer of a rule of the user (`conductrules.review_answer`), logged `by autopilot` with the rule as the reason. No rule, or no offered option: a decision model (event `review-choice`). With no decision start left for the story: the findings question takes `All findings` and the reviewer pick takes its default (`conductanswer.no_start`), with no model and no question; a prompt with no such answer gets one queue question with the safe answer as its recommendation |
| Each other prompt | A decision model (event `plan-prompt`). `answered` gives the `⏩` line, `asked` the queue question, `gave-up` the driver question (`Try the decision again`, `Stop the story`). With no decision start left for the story: one queue question with the safe answer as its recommendation, never a stop answer (a draft keeps `accept`). A text prompt has no safe answer: with no reply, the session stops and the story is blocked |

While a decision runs, the prompt holds its safety deadline (`hold`). A
`review-choice` decision that gave up while no start is left for its story
(the budget of the story, or a retry that ran out of starts) adds no driver
question: the prompt takes the answer of `no_start`, and an open driver
question of an older version is cancelled. `Try the decision again` with no
start left starts no decision. The answer has the flow log entry `trivial:
true`, a fixed reason with the story id and no key `decision`, so `flow next`
shows one `⏩` line. A kill between the answer and its log line gives one answer
and one line: `take_answer` writes the missing line from the events of the
session. The conductor takes no decision on the scope of a story: a plan that changes the
story text, its `Done when` or its dependencies is critical in the job text of
`plan-prompt` (`AP guide decision-model`).

**The rules of the user** (`flowrules.py`, open question 21). A rule is an
entry of the flow decision log with `by user` and a text `rule: <name>
[argument]`. The orchestrator writes it with `AP log --flow F --kind decision
--by user --text "rule: ..."`. The newest entry of a name wins, so `rule:
skip-review off` ends an earlier `rule: skip-review`. An unknown name, an
unknown argument and an entry of another sender are no rule. Each decision job
also lists all entries of the user.

| Rule | Effect, with no model |
|---|---|
| `rule: skip-review [on\|off]` | The supervisor ends the external review of a run at once on a Codex limit, also a short one, and the run goes on with no external review ("The Codex limit of an external review" above). With no rule, only a late limit does this |
| `rule: skip-plan-review [on\|off]` | The reviewer pick of a story plan gets `Skip review`; the findings question gets `None` |
| `rule: reviewer claude\|codex` | The reviewer pick gets `Same agent` when the CLI is the executor of the plan session, and `External reviewer` when it is the external review tool. A pick whose default is `Skip review` keeps it |

**A resume.** `AP resume` (by the user, the supervisor or a decision model)
makes a new session with `restore_from`. Each pass reads `guard.newest` of the
plan session and of the run session and stores the new id. A newer run of the
story that is not a resume (`conductfail.newer_run`) is also followed. So the
conductor never reads the old `failed` session again.

**A failed run** (`conductfail.py`): a run session that ended `failed` and that
no newer run replaced. A `stopped` run is in the last row.

| Case | The conductor |
|---|---|
| Each failed run, also a long limit, with or with no rule | A decision of the event `run-failed` (subject: the story and the session). `fixed`: the model ran `AP resume`, and the conductor follows the newer run. `asked`: the queue question waits. `gave-up`: its driver question |
| The answer of a `run-failed` question | One follow-up `run-failed` decision for the same session. Its event text holds the question and the answer, and the model applies it. The story record marks `answered` and keeps `answer`, so a restart starts no second follow-up. A stop answer (`Stop the story`, `Stop the flow`) runs the stop path of a story (below) and starts no decision |
| No start left: the retry of `gave-up` or the follow-up is used | One driver question of the story (`Stop the flow`, `Try again`). `Try again` sets `grant`: one more start. A run that fails again is a new failed session with its own decision |
| No start left: the budget of the story (`story_decision_starts`, 40) is spent | One driver question of the story (`Stop the flow`, `I resumed the run`) that names `AP resume <session>`: no model can start, so `Try again` would ask the same question again. `I resumed the run` clears it, and the conductor follows the resume. With no resume, the next pass asks again. With no reply, the story is blocked. A resume while the question is open cancels the question |
| A run that ended `stopped` (`AP stop`), with no newer run | One driver question of the story (`Stop the flow`, `I resumed the run`, `Keep the flow paused`) that names `AP resume <session>` and says that a stopped flow can continue with `flow resume`. It has no recommended option and no timer: it waits for an answer, also when the other stories go on. `Keep the flow paused` of the owner runs `flow pause` for the whole flow. With another sender, the question comes again. The conductor never resumes a run that the user stopped and starts no decision for it. A run that a batch of change requests stopped gets no question: the batch resumes it ("Change Requests"). A resume while the question is open cancels the question, and the conductor follows the new run. A resume also wins over an answer that stops the flow. A cancelled question with no newer run blocks the story, and the action of its problem starts with `AP resume <session>` |

The supervisor itself waits for a usage limit and starts the run again at the
reset, with no conductor, no chat and no model ("Restart Policy"). So the
conductor sees a long limit only after the end of `usage_wait`, or at once when the
reset comes after that end ("Long Limits" in `limits.md`). A long limit that fails
a run needs the user: the job text of `run-failed` asks with the recommendation
`Resume after the reset` and never waits in the model. `AP resume <session>` after
the reset continues the run, and the conductor follows it. A plan session that
fails after `usage_wait` gets the `plan` question, as each other failed plan
session. Its timer blocks this story only.

**The driver questions of a story.** A refused worktree, an open merge that
cannot be saved, a start that fails, a plan that `plan check` refuses, a lost
plan session or a stopped run gets one driver question of the story (`Stop the
flow`, and `Try again`, `Plan again` or `I resumed the run`). Its text is fixed and holds ids only. Only that story
waits for its answer. `Plan again` puts the plan session into `superseded`, so a
new one starts. `Stop the flow` runs the stop path of a story. The end stages
have their own table of questions ("The End Stages").

**The stop path of a story** (`conductstop.stop_story`, Story 14). A timer never
stops the flow. `Stop the flow` is the recommendation of each such question
except `run-stopped`, so the timer takes it when no reply comes. Then only that story is `blocked`, with
a reason that names the question and the command that queues it again
(`AP design step <id> --flow <flow> --state queued`). The same write keeps the
question ID in the step field `block_cause`, for the problem record of the
story. A merge conflict of the
story moves to `saved_conflict` in that write. Its dependents are
blocked too, and the other stories go on. The reason of a question with a timer
ends with the sentence `No reply blocks this story only.` Only the answer
`Stop the flow` of the user (`answer.by` is `user`) stops the whole flow.
A decision whose record is lost and whose recovery gave no result blocks its
story in the same way, with no question ("A Lost Decision Record").

A prompt of the run or of the plan session can have no safe answer (a text prompt). With no
reply, the driver stops that session and blocks the story. In a SIMPLE flow, the flow ends in place
of the block. The action of the problem holds the prompt as one line that the driver cut and
cleaned of secrets.

**The end of a part with no reply** (`conductgiveup`, Story 8 of the retry epic). No other story
can go on for these subjects: the design stage, the SIMPLE story, the virtual story `epic` and
the epic step. Their questions never recommend the stop answer. Each question has the response time
`recovery` (15 minutes), and `answer_wait` (24h) is its last deadline ("The Retry Limits").

| Question | Recommended option |
|---|---|
| Design stage: a start or `design start` that fails | `Try again` |
| Design stage: a session with no usable epic | `Start the design again` |
| A decision that gave up, or a lost one, with a decision start left | `Try the decision again` |
| The same with no start left, and a text prompt | None |
| SIMPLE flow: `plan-start`, `run-start`, `no-place`, `run-failed`, `publish` | `Try again` |
| SIMPLE flow: `plan`, `plan-file`, `plan-revise` | `Plan again`. None when the flow has no task |
| SIMPLE flow: `run-budget` | None: only the owner resumes this run |
| SIMPLE flow: `run-stopped` | None, and no deadline: the question waits for the owner ("The Story Stages") |
| Epic step: `epic-publish`, `ci-failed`, `merge-conflict` | `Try again` |
| Epic step: `epic-no-pr` | `Finish with no pull request` |
| Epic step: `epic-user` | None: only the owner can act |

```
 a question ─┬─ an answer of the user ──► the flow goes on, or it stops
             ├─ the timer takes the recommended option ──► one more try
             │        └─ the same failure again ──► no second question ─┐
             └─ no answer, or a stop answer of a timer ─────────────────┤
                                                                        ▼
      `given_up` ──► one problem ──► stop the sessions ─┬───────────────────────────┬─► flow `done`,
                                                        ├─ SIMPLE: publish the      │   `incomplete`
                                                        │  run that failed ─────────┤
                                                        └─ epic: the final request ─┘
```
**Note:** the timer takes an option one time for each subject and question. After that, the
driver ends this part, and it writes one problem with the action of the owner. A SIMPLE flow also
publishes the work of its failed run ("The SIMPLE Stages"). An epic with a merged story opens its
final request ("The end of the epic step").

- The field `taken` keeps the subject and the question. An answer of the user clears it. A requeue
  clears it for the queued stories and for `epic`, and it clears `given_up`. A new run that the
  owner starts does the same for a SIMPLE flow.
- The end does not stop a report model. It waits for the result of that model ("The Report Model").
- The end keeps each branch, worktree and commit. Only the failed run of a SIMPLE flow and an epic
  with a merged story can get a pull request.
- Each pass of the conductor does the rest of an end that a kill stopped. Nothing comes twice.
- A session that cannot be stopped yet, or a publish that waits for its next try, holds the end. A
  later pass tries again.
- A stop answer of the user wins over the end. Before the writes on the host and before the close,
  the driver looks at each question of the flow (`endpass.stop_answer`, but not at a question of a
  session prompt). For a stop answer it stops the flow (`conductor.stop`) and writes nothing on the
  host. A timer answer does not count.
- The next action of the design stage is a new flow for the task.

The decision starts are counted for each story (`decidebudget`): a story has at
most `story_decision_starts` (40) starts, and the decisions of no story (the design
and the flow) form one more group with the same limit. A story with no start
left starts no model and sends no trivial prompt to the user ("The Story
Stages"). A new path that starts a decision checks `decidebudget.starts_left`.
The starts that an accepted retry of the owner adds are in the `grant` of the
decision record and of its `starts.json`. They do not count here ("The accepted
retry").

**The claim.** The conductor holds one claim of the label `driver` with no
step: the stage is `plan` while a story plans and no story runs, else `run`.
`flow status` shows it. A claim of a label ends every other active claim of the
flow (`released`), so an old claim of a chat worker ends at the first conductor
claim. A claim has no `step`; an old `flow.json` that holds one stays valid. The `worker.json` watch lease of the newest plan or run
session of each story goes through `conductlease` (`watch_set`, `end_all`);
`watch-status` shows it as `worker_watched`.

**The end rule.** The watchdog never starts a record in a `conductrec.FINAL`
state (`done`, `stopped`) again, except for the mark `reopening`. Only a
reopening takes a record out of `done` ("The Done State"). A `stopped` record
stays. So the record is `done` only when each story ended in
`flow.json` (`conductend.ended`): it is `done`, `failed`, or `blocked` with no
`conflicts`. The note `the stories ran` is written once. A story that is
`blocked` with `conflicts` waits for its merge, so it keeps its stage. A story
with only a `saved_conflict` ended, so it does not hold the end of the epic.
While a story is not terminal, the step stays `stories` and the state is
`waiting` (`running` when a story record changed in the pass), and the process
polls. A story in `ran`, `ci` or `merge` goes on in the end stages, and a
queued story waits for its dependency. A `done` story that is still in an end
stage keeps the record open until `conductend.close` ended it. A killed
conductor in the state `waiting` is still `pending` for the watchdog.
The rule reads `flow.json` again after the pass: a story that a merge
ended during the pass gets the stage `ended` before the record is `done`.
Before the write of `done`, `conductover.finish` reads `flow.json` again under
`flow.lock`, the lock of a requeue. With a `queued` story it writes no `done`
and makes one more pass. It also writes the problem of the class `story` for each
`failed` or `blocked` story that got none ("The Retry Limits"). A story that the
user queues again after the record is `done` starts a conductor again ("The
requeue").

**The claim readers.** A reader of a lapsed claim or of an unwatched session
checks `conductrec.owns` first: the record is not `done` or `stopped` (a live
or lost conductor, also a `refused` one). For such a flow:

| Reader | Result |
|---|---|
| `flow recover` (`recover.py`) | No item for a part of the flow, only its `why`, except one `continue` item for the flow with a lost conductor: `AP flow conduct --flow ID`. A `refused` record gives no item and names `conductor.log` and `AP flow conduct`, and the driver ends the flow ("The end pass"). While the epic gate runs, the text of the `continue` item and the reason of a live conductor name the stage: `final checks of the epic: <the last news line>`; the restart item is the same, and no chat worker runs the gate. The items of the chat stay |
| `flow next` (`flowwatch.lost_conductor`) | One `QUIET WORKER driver` line for a lost conductor. No other claim and no session gives a line |

A flow that is due, also one with a `done` record, gives one `continue` item,
`AP flow conduct --flow ID` ("How an ended flow opens again").

`flow recover` reports a lost session and a dead conductor, and the watchdog
starts the conductor again (`conductwatch`). No chat starts a worker for it.

**Kill safety.** Each step reads the story record and `flow.json` first and
finds its earlier work: the worktree of a story in `planning`, the plan session
that `superseded` does not name, the run session of the run-step journal, the
done run of a story that is queued again and each decision of the same subject.
So a kill and a restart start no second plan session, run or decision. The conductor reads the sessions through their
`state.json` only and waits with `time.sleep(POLL_S)`. It starts no model of
its own and calls no `wake.deliver`.

### The Limit of Active Stories

A story that plans, runs or merges is active and holds one slot. The key
`[epic] max_active_stories` of the autopilot config sets the number of slots of
one flow. The default is 3.

```ini
# <repo>/.autopilot/config (wins) or ~/.config/autopilot/config
[epic]
max_active_stories = 3
```

```
global config ─► repository config ─► timing.max_active(repo) ─► flows.max_active(info)
                                                                   ├─► ready_steps (which stories start)
                                                                   ├─► set_step (is a slot free)
                                                                   └─► epicexplain (the text for the user)
```
**Note:** one reader gives the limit. The start of a story, the slot check and the
explanation all use it.

| Case | Result |
|---|---|
| No key | 3 |
| A whole number of 1 or more | That number of stories can plan, run or merge at the same time |
| Any other value (`0`, `-1`, `two`, empty) | The driver uses 3. `doctor` and `config-changes` name the key as `invalid`, as for a bad response time |
| A config file that cannot be read | The driver uses 3 |
| A change while a flow runs | The next pass of the conductor uses the new number. A lower number stops no active story: it only starts no new one |

The limit controls only the start of a story. A story that a merge conflict
blocked holds no slot, so another story can start. The correction of that
conflict and the merge after it do not wait for a free slot. For that time, more
stories than the limit can be at work.

The limit is for each flow. It is not a limit for an account across projects.
More stories at the same time use the limit of the account faster.

### The End Stages

A story whose run is `done` goes through the end stages (Story 12,
`conductend.py`): the publish, the CI wait and the merge. So does a story that is
queued again with a done run ("The requeue" in "The Story Stages"). When each
story ended, the driver looks at the stories with no proof one more time. Then the
epic step (`conductepic.py`) opens the pull request of the epic and ends the flow:
`complete` when that request can merge, else `incomplete` with a draft ("The epic
step"). No worker and no chat do this work. A model runs only for failed checks and for a merge conflict.

```
run done ─► ran ─ publish ─► ci ─ the checks permit it ─► merge ─ design merge ─► ended ─► the next ready story
                             ▲ │                          ▲ │
                             │ ├─ failed ─► `ci-failed` ──┘ │ conflict
                             │ │                            ▼
                             └─┼─ a new commit ────── `merge-conflict`
                               │
                               └─ no proof ─► a problem, and only this story is `blocked`

each story ended ─► the last look at the stories ─┬─ a story merged ─► the next pass starts its dependent stories
                                                  └─ each story `done` ─► the epic step ─► flow `done` ─► record `done`
```
**Note:** `ran`, `ci`, `merge` and `ended` are stages of the story record in
`conductor.json`. `ci-failed` and `merge-conflict` are decision models. One pass
does one step of each story, so a story that waits never holds another one.
A story whose remote has no host goes from `ran` to `merge` at once.

| Stage | The conductor | Next stage |
|---|---|---|
| `ran` | First the rule of an open merge in the story worktree ("An open merge"): nothing is published over it. Then `AP publish` of the run in that worktree (`publish_story`), under the retry rule ("The publish and its request"). The final fields of a publish of this run in `flow.json` skip it. Only a remote with no host, such as a local folder, has no checks to wait for (`no_host`). Each other story waits for its checks, also one with no request | `ci`, or `merge`. An open merge of the epic branch: `merge` for a remote with no host. A closed request: `blocked` |
| `ci` | One read of the checks when it is due (`conductci.poll`). A result that permits the merge ends the stage. `failed` starts the fix cycle `ci-failed` (`conductfix`), and its `fixed` ends the stage too. A conflict of the request ends the wait ("The merge after a conflict"). Each other result is no proof: the story becomes `blocked` with no question | `merge`, or `ran` for a commit that is not published, also one that is only on the remote |
| `merge` | `design merge` outside the story worktree (`merge_story`), only with a proof for the published commit. With no proof, the story goes back to its checks (`recheck`). It waits with no question while the merge of the base into the epic branch is not complete (`openmerge.base_first`). A conflict starts the fix cycle `merge-conflict`. A story that is `done` waits for the end of its decision model, gets its cleanup once more and ends | `ended`, or `ci` |

**The publish and its request** (`publishretry.py`, `prhost.py`). A story, the
SIMPLE flow and the epic use the same rules.

```
publish ─► ok ──────────────────────────────────────────────────► next stage
   ├─► temporary error ─► try left ─► wait ─► read the request ─► publish
   │                   └► no try left ─► problem ─► driver question
   ├─► other error ─────► problem ─► driver question
   └─► lost network ────► no try counted ─► a later pass
```
**Note:** a new try repeats the publish only. It never starts a plan or a run
again. A restart of the conductor keeps the count.

- The push of the base merge (`epicsync`) uses the same retry rule with its own
  count (cause `sync-<merge commit>`). Its fetch also does. It opens no request,
  and its success solves only its own problem.
- A temporary error is `HTTP 5xx`, the GraphQL text `Something went wrong while
  executing your query`, `Bad Gateway`, `Service Unavailable`, `Gateway
  Timeout`, `Internal Server Error` or a Git `returned error: 5xx`. A failed
  read of the request is also temporary.
- After each creation or reuse, the driver records the request in
  `requests[<branch>]` of `flow.json` ({url, number, branch, base}).
- Before it opens a request, the driver reads the recorded one, in each state.
  When that one is not open, an open request of the branch takes its place.
  With no record, it lists the requests of the branch in each state. An open
  one comes first, then the newest closed or merged one that opened after the
  start of the flow. A request from a fork does not count.
- A read that fails opens no request.

| Request found | The conductor |
|---|---|
| Open | Uses it |
| Merged, and its head has the commit | Uses it. It opens no new one |
| Merged, without the commit | Opens none. It writes the problem and asks: a story and the SIMPLE flow `publish`, the epic `epic-user`. The epic gate reads the request first, and it asks only when a part is missing ("A merged final request") |
| Closed | Opens none. A story is `blocked` with no question (the step field `pr` holds the URL, "A story with no proof"). The SIMPLE flow asks `publish`, and the epic asks `epic-user` |
| None | Creates one |

The `publish` of a story by hand counts only an open request. So the owner can
use it to open a new request. The `publish` of a fix model is not by hand: the
supervisor of a decision sets `AUTOPILOT_DECISION`, and that publish follows the
table. After a closed or merged request, the story keeps its URL, so the check of
the fix reads `closed` at once and the story waits for the user ("The Result of a
Commit"). A run with no flow also
counts only an open request.

The final request of a flow (the epic and the SIMPLE flow) follows the table
also by hand (`publish`, `design publish`). So a publish by hand opens no second
one. The refusal and the problem give the step of the owner on the host:

| Final request | The step of the owner |
|---|---|
| Closed | Open the pull request again on the host |
| Merged without the commit, or into another base | Open a new request of the branch into the base on the host, then run the publish command again. The open request takes the place of the merged one |

A final request that stays a draft, because the host refused to make it ready,
is no publish for the conductor. It follows the retry rule, and after the last
try the conductor asks `epic-publish`. A draft that the driver wants is a
success: a problem of the flow is open then ("The epic step").

`design start` (`designstart.start_epic`) refuses a repository with no `gh` or
`glab`: the epic needs the request tool at its start. An epic does not start
with no tool. A tool that goes away after the start of the epic merges nothing:
nobody can read the checks, so the result is `unknown` and the story becomes
`blocked`. When the publish finds no tool, the story has no request, and it ends
in the same way.

A story can also go back. A newer run of the story (the user resumed it, or
started one) sends it to the stage `run` (`follow_run`). A branch with a commit
that no publish recorded (`unpublished`), or a publish that a kill stopped
before its request, goes to `ran`: the merge takes the published commit only.

The checks belong to the head of the request on the host. So before the merge
the conductor also compares the story branch on the remote with the published
commit (`conductpush.pushed_elsewhere`). A fix that the user pushed from another clone, or a
remote that Git cannot read, sends the story to `ran`. There `fast_forward`
takes the newer commit into the story worktree, and the conductor publishes it
and waits for its checks. It makes no commit of its own. If no fast-forward is
possible, the story asks the driver question `publish`. The stage `merge` makes
the same check before each new merge (`conductpush.behind`): the user can push a
commit while its question waits, and the publish of a fix model can stop before
its request. A commit that the epic on the remote already has is no newer one.

The manual `design merge` has the same rule (`epicmerge.require_no_newer`): after a
fix commit to a published story, run `AP publish <session> --step <sid>` again before
`design merge`. Before a new merge it reads the story branch on the remote. It stops
on a commit that neither `published_sha` nor the epic branch has, and when it cannot
read the remote. The error names the next steps: take the commits into the story
worktree, then `AP publish`. A branch that the host deleted has no such commit. A
`done` story and a stopped merge whose merge commit exists get no read. A stopped
merge with no merge commit gets it, also when a manual merge of another story
completes it first.

The user can also merge the request of a story on the host. Then the remote has
a commit that the integration worktree does not have. So
`design merge` first takes the new commits of `epic/<slug>` from the remote
(`epicmerge.take_remote`), as a fast-forward only. Then it ends the story as
each other merge does. If no fast-forward is possible, it refuses the merge and
changes nothing.

The same is true for a story with a merge conflict: the user can resolve the
conflict in the request and merge it on the host. Then the epic on the remote
has the published commit (`conductpush.in_epic`), and `design merge` ends the
story. The conductor looks for this when no fix cycle is open, before each
attempt of `merge-conflict` and before its limit question. So no model starts
for the merged work, and the story gets no second request. A commit that a fix
model left in the story worktree stays there: the cleanup keeps the worktree.
A squash merge leaves no such commit, so the fix cycle goes on.

**The stage progress** (`conductprogress.py`). A time limit, a kill or a usage
limit can end a fix model after its commit. Then only the rest of the work must
follow, and no new model starts for the work that is there. The driver reads
four facts from Git, the host and its record. No fact follows from another one:

```
the commit of a fix model is in the branch, with nothing half done ─ no ─► a fix attempt
   │ yes
   ├─ the epic branch has it ─────────────────────────────► `merge`: the story ends
   ▼ no
`flow.json` and the head of the request have it ─ no ─► `ran`: publish it
   ▼ yes
its checks passed ─ no ─► `ci`: wait for its checks
   ▼ yes
`merge`
```
**Note:** the first `no` gives the stage where the story goes on. The report of
a model proves none of these facts.

The commit counts only when it is newer than the commit at the start of the
decision (`head` of its record), no merge is open and no tracked file has a
change. For `merge-conflict`, it must also have the commit of the epic branch
that conflicted.

A model must also have made the commit: the tip of the branch equals `end_head`
of the decision record. At the first end of each start, the driver records
`end_head`. It is the tip when that start moved the branch from its `head`. Else
it keeps the value before, or `head` of the decision. So a commit that the owner
makes later is no fix. Only when the user answered the driver question of the
decision does the driver take each later commit. An answer of a timer does not
count. A record with no `end_head` gives no commit.

`AP resume` can start an ended start again. The owner can make a commit before
that. So the resume saves the tip as the new `head` of the start before the new
model starts (the step `decision-head`, `decidetries.save_head`):

```
start ends ─► commit of the owner ─► AP resume: `head` = tip ─► the new model ends
                                                                      │
                                              the tip is still `head` ┴ the tip moved
                                                       │                     │
                                              `end_head` stays: no fix   `end_head` = tip: a fix
```
**Note:** only a commit after the resume counts as the work of the new model. A
start with no recorded end keeps its `head`, because its commits are of the
model. When the new supervisor registered, a rerun of the resume changes nothing.

| Field of `progress` | Written | Content |
|---|---|---|
| `conflict` | At a conflict, before the fix | The commit of the story and the commit of the epic branch (for the final request: the commit of the base) |
| `publish` | After the publish | The published commit and its request |
| `merge` | When the story is `done` | The published commit and the merge commit of the epic |

A new cycle does not remove `progress`. The result of the checks is not in it: the
CI record of the commit (`commits[<commit>]`) holds it. So a result counts only for
the same commit and the same request, and a commit with a result needs no new read.

A decision whose commit the driver took is `taken` in its fix cycle. The story
goes to `ran`, and the stages publish, test and merge the commit. The cycle and
its used attempts stay, also when `publish_again` or `recheck` sends the story
back. Checks that fail, or a new conflict, start the next attempt of the same
cycle.

**The result of the checks** (`conductci.py`). "The CI Wait" gives the reads,
their times and the results. The field `ci` of the story record ({url, sha, t})
names the request and the published commit that the story waits for. The result
is in the CI record of this commit (`commits[<commit>]`). So a conductor that
starts again goes on with the same wait.

A publish can replace the request while a `ci-failed` decision goes on. Its model can still work
in the worktree. So no check of the old or the new request merges or blocks the story then, and
only the decision goes on. After its end, the field `ci` gets the new request. When the record of
the decision is lost and its recovery gives no result (`unrecovered`), its model can still run.
Then the story gets no merge: the driver blocks it, as for each lost decision.

| Result | The conductor |
|---|---|
| None yet | Reads again in a later pass |
| `passed`, `skipped`, `none`, `merged` | The stage `merge` |
| `failed` | The fix cycle `ci-failed` |
| `unavailable`, `unfinished`, `skip-refused`, `unknown`, `closed` | A problem, and the story is `blocked` ("A story with no proof") |

**The proof before a merge.** The conductor merges a story only with a proof for
the exact commit that it merges (`proof_of`). One of these is a proof:

| Proof | What it says |
|---|---|
| The CI record of the commit (`conductci.merge_ci`) | The driver read the checks of this commit for this request, and the result permits the merge (`ciwait.MERGEABLE`: `passed`, `skipped`, `none` or `merged`) |
| The epic on the host has the commit (`in_epic`) | The user merged the request on the host |
| The remote has no host (`no_host`) | Nothing runs checks for this remote |
| The story is `merging` with this commit | A kill stopped this merge. Its proof came before it |

With no proof, `recheck` sends the story back to the stage `ci` in one write. The
fix cycles are new, but a cycle whose commit is `taken` stays. A commit that has a CI record goes on with its old wait.
So a commit with no result, and an old story in the stage `merge`, read their
checks first. A story whose publish did not end goes back to `ran`. A publish
during the wait moves the wait to the new commit (`conductci.stale`), and the used
fix attempts stay. So a failed result of an older commit needs no fix. When the story gets
another request during a read of the checks, the pass ignores the result of that read. The
next pass reads the new request. A question of the `ci-failed` cycle can still be open then. A
stop answer of the user to it stops the flow, also when the new checks pass (`stop_answer`).
With no answer, checks that pass cancel the question. The manual `design merge` reads no checks,
but it refuses a story that is blocked with no proof.

**The merge after a conflict.** The decision model only makes and publishes the
resolution. It never merges the story.

```
conflict ─► `merge-conflict`: merge the epic branch, resolve, test, commit, publish
                                     │ `fixed`
                                     ▼
            recheck: a new CI record ─► the checks of the new commit ─► the proof ─► design merge
```
**Note:** the conductor waits for the checks of the resolution, as for each other
commit. Then it merges it.

- `fixed` needs a new published commit that has the epic head of the first start
  in it, and no open merge in the story worktree (`decidecheck.resolved`).
- The fix cycle ends before the merge (`resolution`). So a new conflict gets its
  own cycle.
- A conflict that the user resolved and published gets no decision, when no
  cycle is open. Its new commit waits for its checks in the same way.
- A host runs no checks for a request that has a conflict. So the CI record of
  such a story is `strict`: a `none` needs a merge state that is not `unknown`
  ("The Result of a Commit"). When the host still says `conflict` and no check is
  required, the story goes on to `design merge`, which finds the conflict by Git.
- A required check never starts for a request with a conflict. So when the host
  says `conflict`, the driver makes a trial merge in Git, which changes no branch
  (`conductpush.epic_conflicts`, Git 2.38 or later). With a conflict there too,
  it records the conflict and starts `merge-conflict`, with no `design merge`.
  Before that, it moves the epic worktree to the branch on the remote, as
  `design merge` does (`conductpush.take_epic`): the fix model merges the local
  branch. When the worktree cannot move, the story asks the question `merge`.
- A kill between the answer `Try again` and the `recheck` gives one merge later:
  the `recheck` is one write, and the story merges the commit that its record
  names.

**A story with no proof.** When no result permits the merge, the driver asks no
question. It writes a problem of the class `ci` with the action of the owner
("The Retry Limits"). Then it sets the story to `blocked`, with the commit in
the step field `no_proof`. An active conflict moves to `saved_conflict`. The driver does not close the
request (with the cause `closed`, it is not open). The stories
that need this story are `blocked` too, and the other stories go on.

| Cause | The action of the owner |
|---|---|
| `failed`, and no fix attempt is left | Correct the failed checks |
| `unavailable` | Make a runner available and start the check again |
| `unfinished` | Find out why the check does not end |
| `skip-refused` | Run the skipped check, or change the rule of the branch |
| `closed`: the request is closed, or merged without the commit | Open the pull request again or a new one, or run the publish command by hand. The final request: open it again on the host |
| `unknown` | Look at the login of `gh` or `glab` and at the pull request |
| `unknown` with the cause `other-head` | Look at the branch of the pull request. A commit that the user pushed gets its publish first, as above |
| The story has no request | Install `gh` or `glab`, log in and queue the story again |

**The last look at the stories.** When each story ended and no other work is left,
`last_look` reads the checks of each story with no proof one more time, before
the epic step. This is a forced read of the same commit: it starts no new wait,
counts no try and sends no request to the host.

```
story with `no_proof` ─► forced read ─► save the result ─► mark `last_look` ─┬─ permits the merge ─► design merge, problem `solved`
                                                                             └─ no proof ─► the story stays `blocked`
```
**Note:** the mark comes after the saved result, and the merge comes after the
mark. So a kill at each point loses no read and no merge.

- After a merge, the epic step waits for the next pass. This pass starts the
  dependent stories, and the epic step comes when each story ended again.
- A look with no network, or with checks that run again inside `ci_wait`, gets
  no mark. The epic step waits for it. With no network, a new look comes one time
  each minute. After `network_wait` with no network, the look gets its mark and
  the epic step goes on.
- A look that finds another head (the user pushed a commit) keeps the old result
  and gets the mark. The epic step does not wait for that commit. To use it,
  queue the story again.
- When `design merge` refuses such a story, the driver writes one more problem
  and asks nothing.

**The active and the saved conflict.** `flow.json` keeps the merge conflict of a
story in one of two places. Only an active conflict is work for a fix cycle:

| Fields of the story | When | Effect |
|---|---|---|
| `conflicts` (the files) and `conflict_sha` (the commit that conflicted): active | `design merge` found the conflict, or a merge of the epic branch is open in the story worktree. The story is `blocked`, `queued`, `planning`, `running` or `merging` | The story did not end (`flowdone.conflicted`). A fix attempt or a later publish resolves the conflict. `design merge` refuses the commit that conflicted |
| `saved_conflict` (both fields): saved | The story became `failed` or `blocked` for another reason: a stop answer, `design step` or a dependency | The story ended, so it does not hold the end of the epic. No fix attempt starts |

`flows.set_step` moves the fields in the write that changes the state, so a kill
leaves no half state. A story that becomes `queued` gets its conflict back. A
manual `design merge` also takes a `blocked` story with a saved conflict, when its
published commit is a later one. When that merge conflicts again, the conflict
stays saved. A merge that succeeds removes the fields. So nobody edits
`flow.json` to go on with a resolution that came after a timer.

**A lost network.** A publish or a merge that fails with no network asks no
question (`conductpush.offline`): the timer of the question would block the
story of a user who is away. The flow log gets one note with the problem, and a later
pass tries again, and the publish counts no try. The network is off only when the address of the remote
(`remotes.connect_url`: its own scheme and port) does not answer and Git cannot
read the remote. Each other refusal asks. The epic step and a SIMPLE flow use the
same rule.

```
refusal ─► network off? ─no──► the wait ends ─► the question of today
               │ yes
               ▼
         first loss in retry.json ─► `network_wait` over? ─no─► a later pass tries again
                                          │ yes
                                          ▼
                              problem record ─► the question of today
```
**Note:** the wait has one end, `network_wait` (24h) after the first loss. A new
conductor keeps the time of the first loss.

- A publish, a merge or a base sync that works ends each network wait of the flow.
  So does a refusal that finds the network on. The next loss has a new start.
- More than 30 minutes between two tries do not count: the machine slept, or no
  conductor ran.
- The problem has the class `network` and the command of the owner (`AP publish`,
  `AP design merge` or `AP design publish`). After that end, each new try with no
  network asks again at once.

A newer run, a requeue (`design step <id> --state queued`) and an end with no
merge (`failed`) take the story away from its fix cycle (`release`). The
conductor then stops the decision model that still runs, because it would
commit in the worktree of the new work. It also cancels the open questions. A
requeued story with a done run then comes back to these stages with new cycles.

A story that waits for its checks stays `running` in `flow.json`. So it keeps
its slot ("The Limit of Active Stories"). A story with a merge conflict or with no proof is
`blocked` and holds no slot.

**The fix cycle** (`conductfix.py`, open question 22). One attempt is one
decision model ("The Decision Model"). The second start of `decide` for a lost
result is inside the same attempt. A cycle has 1 + `fix_retries` attempts (3 by
default), and an answer that accepts a retry can add one more. The next attempt
waits for `fix_retry_delay` (0 by default). Both events use the same rules:

| The end of an attempt | The conductor |
|---|---|
| `fixed` | Goes on. For `ci-failed`, the driver checked that the new checks permit the merge. For `merge-conflict`, it checked that the resolution is published, and the checks come next |
| `asked` | Waits for the queue answer. `Stop the story` and `Stop the flow` run the stop path of a story. Each other answer goes into the text of the next attempt |
| `gave-up` or `no-merge`, but the commit of the fix is there ("The stage progress") | Goes on at the first stage that is not complete, with no question and no new model. An open driver question of the decision is cancelled. A stop answer of the user, or a model that the user stopped, wins |
| A `fixed` that the real state refutes: the checks of the fix failed, or the model of the epic did not push its commit (`checks`), a publish replaced the request (`new-pr`), or the conflict has no published resolution (`no-merge`) | Starts the next attempt with no question. So a flow with no user present uses all attempts |
| A `fixed` whose checks need the user (`closed`, `unavailable`, `unfinished`, `skip-refused` or `unknown`: `ciwait.NO_PROOF`) | Starts no attempt: no check failed. The CI record of the commit has this result, so the next pass blocks the story with its problem and asks no question |
| A `fixed` whose checks have no result at the end of `ci_wait` of the commit: they still run (`pending`), or no read was possible (`lookup`) | Asks no question, because no check failed. The CI wait of the story goes on with the same CI record in the same cycle (`LATER`), and the next read ends it. Checks that fail then use up the attempt |
| Each other `gave-up` | Waits for the driver question of the decision. `Try the decision again` reads the real state again: checks that permit the merge now end the cycle, checks that need the user now block the story, else the next attempt starts. A commit that somebody pushed to the story branch starts no attempt: the conductor publishes it and waits for its checks. The driver looks for this push first, before it reads the state again. The epic has its own rule ("A push of the user"). Each other answer runs the stop path of a story |
| No attempt is left, the question of the model has no answer, or the budget of the story (`story_decision_starts`, 40) is spent | `ci-failed` of a story: writes the problem and blocks the story, with no question ("A story with no proof"). `merge-conflict`, and both events of the final request: writes the problem `fix:<story>:<event>:<base>` when no attempt or no start is left, then asks the limit question. `Try again` of the owner starts a new cycle of attempts |

**The accepted retry** (`fixtries.py`). An answer to a model question, `Try the
decision again` and `Try again` ask for one more attempt:

| Answer of | No attempt left | No decision start left |
|---|---|---|
| The owner | One more attempt, each time | The driver adds the starts of this one attempt. They do not count in the budget |
| The timer | One more attempt, one time for each event of a story | No attempt: the end of the cycle, as in the table above |

The story record keeps the question that used the extra attempt of the timer
(`allowance`). A new cycle keeps it, and a requeue of the owner clears it. The
driver writes the grant before the decision starts, and the decision record holds
the question. So a kill between the two gives the attempt one time. A verified fix
or a merge solves the problem of the cycle.

**An open merge** (`openmerge.py`). A kill, a time limit or a model that asks can
leave a merge open with staged files. The model never aborts it. The driver uses
these rules:

| Worktree | Open merge | The driver |
|---|---|---|
| Story | A commit of the epic branch | Keeps it: the next attempt goes on with it |
| Story | A commit of the epic branch, and the merge changes no file | Aborts it, and the publish goes on: it holds no work and no conflict |
| Story | Another commit | Saves it, then aborts it |
| Story, before a new plan | Each commit | Saves it, then aborts it: new work never starts on an open merge |
| Integration | A story merge that a kill stopped | Saves it, aborts it, and merges the story again |
| Integration | The base, and the fix cycle can go on | Keeps it. Each story merge waits, with no question |
| Integration | The base with no attempt left, or an unknown commit | Saves it, then aborts it |
| Integration | Each commit, and a push of the user ended the cause of the fix cycle | Saves it, aborts it, and takes the push as a fast-forward ("A push of the user") |

The save is in `flows/<flow>/merges/<owner>-<start>-<merge head>/`: `merge.json`
and a copy of each file. The owner is the story id or `epic`. The driver reads
the copy again before the abort. When the save fails, the merge stays open, and
a problem names the files. An untracked file that the abort would delete (a file
in place of the folder of a saved file, or a file below a saved path) stops the
save too: move it away, then try again. A kill between the save and the abort makes no second
save: the next pass finds the first one and aborts the merge. The next fix attempt gets the newest save back once. A
conflict file comes back only when its three Git stages are the same. Another
file comes back only when both merge parents have the same entry for it. The
event text names each other file and the save folder, also a file whose copy is
lost or damaged.

The story merges also wait after the model committed the merge of the base, until
the driver checked it. While stories are left, `conductepic.base_cycle` goes on
with that cycle. When the model committed the merge and did not push it, the
driver pushes it (`conductepic.land`, through `epicsync.sync`). A refused push or
an epic worktree with a file that is not committed asks `epic-publish`, also
while stories are left: no story can merge before the user corrects the cause.

**The driver questions.** Each one has the options `Stop the flow`
(recommended) and `Try again`. Its text is fixed: ids and the result class only.
The flow log holds the problem. Only that story waits for the answer. When the
timer takes the recommendation, only that story is `blocked` (the stop path of a
story), and its conflict is saved ("The active and the saved conflict"). A story
of the stage `ci`, `merge` or `publish` that the timer blocked starts again only
with a requeue. Its run is done, so it goes on at these stages with no new plan
and no new run.

| Question | Why | `Try again` does this first |
|---|---|---|
| `publish` | `AP publish` was refused or has no try left, it recorded no request to merge, the story worktree cannot take a newer commit of the remote, or the work of an open merge in it cannot be saved | Gives the publish new tries (`retry.renew`), then the next pass publishes again |
| `merge` | `design merge` was refused | Nothing: the next pass merges again, or publishes a newer commit of the story first |
| `merge-conflict` | The limit of the fix cycle | A new cycle. A newer commit of the story, or one whose publish did not end, is published first |

An older driver asked two more questions, `ci-failed` and `ci-other`. The
conductor asks them for no story now, but it still takes the answer to an open
one. `Try again` of the user starts the wait of the commit and its runner tries
again. `ci-failed` also starts a new cycle.

**The epic step.** Before the record is `done`, `conductepic.epic` ends the
epic with a gate (Story 14). It starts when each story ended. The gate gives the
result `complete` with a normal request, or `incomplete` with a draft.

| The stories | The end of the epic |
|---|---|
| Each one is `done` | The gate, with a normal request. The flow ends `complete` |
| At least one is `done`, and one is `failed` or `blocked` | The gate, with a draft that lists the open problems. The flow ends `incomplete` |
| None is `done` | No request and one note. The flow ends `incomplete` |

Each pass goes through the gate in this order. A step that has nothing to do
goes on to the next one.

```
open fix cycle ─► merged request? ─ no ─► base into epic/<slug> ─► publish once ─► read ─► ready ─► last look
     │                 │ yes                  │                                     │
     │                 │                      ├─ conflict ─► merge-conflict cycle   ├─ wait ─► the next pass
     │                 │                      └─ no network ─► wait                 ├─ conflict or failed ─► fix cycle
     │                 │                                                            └─ user ─► epic-user question
     │                 ├─ complete ─► `ready` ─► flow `done`
     │                 └─ a part is missing ─► epic-user question
     └─ a cycle that is due runs first
```

**Note:** Each pass runs the steps in this order. The flow becomes `done` after a clean
last look, or when a question has no answer ("The end of the epic step"). A restart
starts the same pass again from Git and the host.

The gate writes its news as notes of the flow log with the key `epic_stage`
(`epicstage.py`). A line has fixed text and ids, and a restart of the conductor
writes none a second time:

| Line | When |
|---|---|
| `final checks` | The gate starts (once for the flow), each time only the user can act, and when the request can merge while a problem of the flow is open (the reason says it) |
| `base merged into the epic branch` | `epicsync` merged the base and pushed (one line for each merge commit) |
| `conflict corrected` | A `merge-conflict` decision was checked against Git (one line for each decision) |
| `checks corrected` | A `ci-failed` decision was checked against the host (one line for each decision) |
| `ready to merge` | The last look is clean, and no problem of the flow is open |
| `waiting for the host` | The state is not known yet: the next pass reads it again |
| `explanation of the changes` | The report model starts ("The Report Model"). It says nothing about the request |

`flow next` shows each line once as `◆ <line>: <reason>` (also the last line of
a `done` flow). `flow status` shows the last one as `epic_stage`, `flow recover`
names the stage in its text, and the report of a terminal ends its **Pull
request** line with `ready to merge`, or with the last line about the request and its reason.

1. A fix cycle of the epic that is open (`open_cycle`) goes first. While it is
   due, the request is not read: the old result stays. A push of the user ends
   the cycle with no model ("A push of the user").
2. `base` first looks for files of the epic worktree that are not committed
   (`epicdirty`). They hold the merge and the publish: the conductor keeps them
   and looks again (step `worktree`). After the last try it opens a draft
   request from the pushed commits (`from_pushed`), writes the open problems into
   it and asks `epic-publish`.
   With a clean worktree, the gate first reads the recorded final request when
   each story ended ("A merged final request"). Then `epicsync.sync` merges the
   base into `epic/<slug>` and
   pushes it. A conflict is a cycle `merge-conflict`. A lost network waits. A
   temporary server error gets new tries ("The publish and its request"). The
   last one, or another refusal, asks `epic-publish`.
   Each merge gives a new head with new checks. So the merges of the base in a
   row have a limit (`retry.base_limit`):

   | `retries` | Merges of the base in a row |
   |---|---|
   | 0 | 1: with no merge, the request stays behind its base |
   | 1 to 50 | the value of `retries` (2 by default) |

   After the last one the base stays out, and the gate judges the last head. Git
   holds the count (`epicsync.base_merges`). A fix and `Try again` start it again.
   Only the last look (step 5) can add one more merge.
3. `design publish` runs until the request is open and proved ("The Proof of the Request"), with
   the text of `conductpr.py`, no model and `close=False` (`steps.publish_epic`), so the publish
   does not end the flow.
   It follows "The publish and its request". The manual `design publish` does not
   end the flow too: the gate still reads the request and makes the last look. While
   a problem of the flow is open (`flowend.blocking`), the
   request opens as a draft with the list of the problems, and an older draft
   stays one. A host with no drafts gets a normal request with the list.
4. `epicready.read` reads the final request for the head of the branch
   (`checks`), with the same CI record as a story: `ready`, `conflict`,
   `failed`, `wait` or `user`. A result of an older commit is `wait`. `ready`
   needs the merge state `clean`. A result with no proof (`ciwait.NO_PROOF`),
   also with no `gh` or `glab`, writes a problem and asks `epic-user`.
5. At `ready`, the report model writes the explanation ("The Report Model"). Then
   the conductor makes the last look (below). After a clean one,
   `flowend.close` ends the flow: `FLOW done`. A live session keeps it open with one
   note and no question, and the next last look comes 60 seconds later. A
   missing approval is `ready` too: it is no problem, so the request stays a
   normal one.

**A push of the user** (`conductepicpush.py`). The user can correct the final request by
hand while a fix cycle is open. Then no model starts for the old commit:

```
the cycle wants an attempt ─► did a push of the user end the cause? ── no ──► the attempt
                                      │ yes
                                      ▼
        fetch ─► save and abort an open merge ─► fast-forward ─► new cycles ─► the gate reads the
          │                                           │                       checks of the push
          └─ no network ─► the next pass              └─ a refusal ─► epic-publish question
```
**Note:** the driver looks for a push before each attempt, also after the answer `Try the
decision again`. While a model runs or a question waits, it does not look.

A kill can come between the start of a decision and the save of its ref. The restarted
conductor saves that ref first (`conductfix.unsaved`), also before the base step of the
gate. So it takes no push while that model can work in the epic worktree. The same rule applies
when the cycle goes on with the commit of a used attempt, in the epic and in a story. A story in
the stage `ci` saves the ref before it reads a check result (`conductend.ci_stage`). The
conductor pushes, publishes or merges no commit before it saved the ref of a newer decision.

| Event | The push counts when |
|---|---|
| `ci-failed`, from a clone | The epic branch on the remote has a commit that the local one does not have |
| `ci-failed`, from the epic worktree (also a manual `design publish`) | The remote has the local head, and this head is new |
| `merge-conflict`, from a clone | The pushed commit has the local head and the newest base |
| `merge-conflict`, from the epic worktree | No merge is open, the base is in the branch, the remote has the head, and this head is new |

- A head is new when the gate did not read its checks, and when it is no commit of the
  newest model or of the last conflict. So a commit of a model with failed checks still
  starts the next attempt. When the driver cannot read the record of the decision, only a
  push from a clone counts.
- Each other push, and a failed read of the remote, change nothing: the cycle goes on.
- The stop answer of the user comes first: the flow stops, and the push stays on the remote.
- The driver fetches the commit before it ends an open merge. When the save of the merge
  fails, the merge stays open. When the fast-forward fails, the saved work stays. Both ask
  `epic-publish`, and no model starts. `Try again` takes the push again.
- The saved work does not come back later: its base commit is in the branch.
- The flow log gets one note, and no line `checks corrected` or `conflict corrected`: nobody
  checked the push yet.

**The last look at the final request** (`conductepicend.ready`). The CI record keeps a
`ready` result for a head, and the gate reads the host no more for it. So the gate reads
all of it again before each end of the flow with an open final request:

```
the remote: a new commit on the base or on epic/<slug>? ── yes ───────► step 2 in the next pass
        │ no                                            ── no answer ─► step 2 with its network rules
        ▼
the proof of the request ── a failed read ─► a new try ── no proof ─► epic-user question
        │ proved                 (no proof, but the branch moved since the checks: a later pass)
        ▼
one new read of the conflict and the checks ── no answer ─────────► wait, read again later
        │ clean                             ── conflict or failed ─► fix cycle
        ▼
`ready to merge` ─► `flowend.close` ─► flow `done`
```
**Note:** each result that is not clean goes back to the gate. A later pass makes the last
look again.

- **The remote** (`epicstory.ahead`). A new commit or no answer clears `epic.synced`, so the
  step `base` runs in the next pass. It takes the commit, and its new head has new checks.
- **The limit of the base merges.** At the limit, a base that moved gets one more merge for
  each end of the flow. `epic.last_merge` keeps it: `end` is the count `ends` of
  `flow.json`, `due` is true until `base` made the merge, and `head` is the epic head before
  it. When the read gave no answer and the base did not move, `base` removes the field, so a
  later move still gets the merge. After the merge, the last look does not read the base: the
  conflict state and the checks of the head decide.
- **The proof** (`epicready.prove`). A failed read and an older head of an open request are
  a failed try of the publish retry rule (`publish_retries`, `publish_retry_delay`): no new
  read comes before the delay ends. The next last look comes 60 seconds later, so the
  passes in between read no remote. With no try left, and for a request that does not agree,
  it writes a problem and asks `epic-user`.
- **A branch that moved.** A push can come between the checks and the proof. A push from the
  epic worktree moves the local and the remote branch together. So with no proof, the driver
  looks at both again. When one has a new commit, it writes no problem and asks nothing. A
  later pass reads the checks of the new head.
- **The new read** (`epicready.last_read`). It never uses the stored result. No answer
  removes this result, writes `waiting for the host` and holds the next last look for
  60 seconds. It is no failed try. The normal reads count the failures, and after the
  last retry they ask `epic-user`.
- While a question of the epic step is open, a last look that is not clean changes nothing.
  The question stays, and the gate goes on after its answer.
- The report model runs before the look, so nothing changes between the look and the end.
- A merged request has no last look: nothing is left to merge.
- A change that comes after the last look belongs to the owner. The driver and the chat
  correct nothing then ("The Done State").

**A merged final request** (`mergedrequest.py`). The owner can merge the request
while a base sync or a publish is still due. So the gate reads the recorded request
(`requests[<epic branch>]`) before `epicsync.sync`, before `design publish` and
before the request from the pushed commits. An open request of the branch takes its
place (`prhost.find`).

```
recorded request ─► merged? ── no ──► the gate goes on as before
                      │ yes
                      ▼
          fetch its head ─► what does the head lack?
             ├─ nothing, and the proof passes ─► save it ─► `ready` ─► flow `done`
             └─ a part ─► a newer merged request of the branch?
                            ├─ yes ─► the same check of this one: its result counts
                            └─ no ──► one problem ─► the question `epic-user`
```
**Note:** the paths of a merged request make no base merge and open no request. When the newer
request lacks a part too, the problem and the question are about that one.

| Part | The check |
|---|---|
| The base | The request goes into the base of the flow |
| Stories | The head has the `merged_sha` of each `done` story |
| Backlog | The history of the head has the file of each backlog item of the flow |
| Design move | Only when each story is done: the head has the file in `designs/completed/` and not the old one. No check for a design in another folder, or for one that no commit of the epic branch had |
| Later work | With no other part missing: `prhost.proof` for the local head of the epic branch ("The Proof of the Request"). A head that comes after the local head has all the local work, so the proof is for that head |

- **A newer merged request** (`prhost.newer_merged`). The owner can open the new request
  and merge it before the answer `Try again`. When the recorded request lacks a part, the
  gate takes the newest merged request of the epic branch into the base that opened after
  the recorded one. When the host does not list the recorded one, the limit is the start of the
  flow. A request from a fork, into another base, or a closed or older one does not count.
  A failed read of the list is a failed read of the request.
- A complete request also needs a merged verdict of the CI record of its head. Then the
  driver saves the request, the publish fields and an empty `epic.proof` in one write,
  and it clears `epic.synced`. `ready` reads the proof and closes the flow, with no last look.
  This is the only write of a merged request: one that lacks a part is never recorded.
- While a live session or a write that waits holds the end, the next read of the request
  comes 60 seconds later. In this time, the gate runs no step, also no step of a fix cycle.
- A failed read of the request merges no base. It counts as a try of the retry rule.
- The question names the missing parts: story ids, the number of backlog items and fixed
  words. The problem `publish:epic:merged-<head>` has the file names. Its action:
  `AP design publish --flow <flow>`, a new request on the host, then `Try again`. When a
  newer merged request lacks a part too, its problem solves the one of the older request.
- `design publish` by hand commits and pushes the rest, and it opens
  no new request after a merged one without the commit. It does not end the flow, and the
  question stays open: `Try again` lets the gate go on.
- A complete merged request gives the result `complete` with no open problem. The news line
  is then `ready to merge: <request>: merged`: there is nothing left to merge.
- At an end with no result, `last_request` accepts a complete merged request and saves its
  proof. A proof that waits is tried again. A missing part gets the same problem.
- The checks of the final request can read `closed` when the request is merged without the
  head of `epic/<slug>`, such as after a base merge of the gate. So `no_proof` reads the
  recorded request first. A merged one goes the way of this section. This read follows the
  retry rule of the base sync, because no base sync runs while a fix cycle is due. The last
  failed try asks `epic-publish`.

**The end of the epic step** (`flowend.py`). A flow with a merged story ends
with its final request, when the host can open one.

```
gate says `ready`, last look is clean ───► close
`Finish with no pull request` ───────────► close
a question with no answer, or the same
failure after the timer took its option ─► stop the sessions ─► request from the ─► close
                                                                pushed commits

close: solve the stale problems ─► write the open problems into the request ─► flow `done`
```
**Note:** the two upper lines need no new request. The third line opens one only when no
request has the last merge. It makes no commit, no push and no base merge.

- A problem is stale when its work is over, such as a problem of the design stage
  after the stories ran. The driver solves it, so it makes no draft.
- A story that did not end gets `blocked` first, so the list has it.
- "The list of problems in the request" gives the draft state and the text.
- When the request cannot open, the problem `publish:epic:<cause>` names the pushed
  branch and the reason. The flow ends all the same.
- `Stop the flow` of the user and `flow stop` open no request.
- The driver never merges the final request. After the end of the flow, it only
  reads this request, for the clean-up ("The Later Merge"). It sets no commit
  status and makes no hold branch.

**A dirty epic worktree** (`epicdirty.py`). Changes that are not committed
hold the base merge and the publish. An open merge is not this case: it goes to
the fix cycle.

```
epic gate ─► worktree dirty?
  no  ─► merge the base ─► open or reuse the final request ─► checks
  yes ─► record the files ─► look again after `worktree_retry_delay`
            ├─ clean ─────► the same path as "no"
            └─ still dirty, no try left ─► the remote head has each done story?
                                            ├─ yes ─► draft request from the pushed commits
                                            └─ no  ─► no request, record the blocker
                                          then: the problem and the question
```
**Note:** the second path changes nothing in the worktree. It makes no commit,
push or base merge.

- The driver first finishes a publish that a kill stopped (below).
- The driver keeps each other file. It saves the exact files and the stage in
  `epic.dirty` of `conductor.json`, and it asks no question while it waits.
- A `git status` that fails is no clean worktree. It holds the gate in the same
  way, and `epic.dirty` then has `unread` and no file.
- The base merge and `design publish` of the conductor look again under the Git
  lock (`steps.refuse_dirty`). A file that changed after the look holds them
  with no try counted. The conductor commits only its own paths there.
- While stories are left (`base_cycle`), the driver opens no request from the
  pushed commits. It writes the problem and asks `epic-publish`.
- Before the pushed head, the driver reads the recorded request ("A merged final
  request"): the host can delete the branch of a merged request. A complete merged
  request writes no worktree problem and asks no question.
- The request from the pushed commits takes the commit that Git fetched, not
  only the one that `ls-remote` named.
- The request from the pushed commits takes its text from the pushed commit
  (`git show`), and one line names that commit. It is a normal request only
  when the host or the tool has no drafts.
- `epic.pr` then has `published_all` false. So the normal publish runs when the
  worktree is clean, reuses this request and marks it ready.
- The problem names the local files, the backlog items that did not land and
  the move of the design to `completed/`.
- `Try again` gives the looks new tries. A clean worktree solves the problem.

**A stopped publish** (`publishwrites.py`). A publish writes the backlog items
and the design move in the epic worktree, then commits them. It records each
write before the first change of a file, so a kill leaves no file without a record.

```
publish: record ─► write ─► commit ─► clear the record
                      │ kill
gate or next publish ─┴─► HEAD has each new state? ─ yes ─► mark the items
                              │ no
                          each file is a recorded or HEAD state? ─ no ─► change nothing
                              │ yes
                          backlog write: write the rest, commit, mark the items
                          design move:   back to HEAD
```
**Note:** the driver changes a file only when all recorded files are as the
publish or HEAD left them.

The record is `epic.writes` of `flow.json`:

| Field | Value |
|---|---|
| `message` | The commit message |
| `move` | True for a design move, false for a backlog write |
| `files` | For each path: `before`, the SHA-256 of the exact bytes before the write (null: no file), and `new`, each new text with its SHA-256 (null: no file) |
| `temps` | The exact path of each temporary file of `atomic_write` |
| `items` | The keys of the backlog items that the write lands |

- The gate (`epicdirty.look`) finishes under `git_lock`, after the checks of the
  held state, of the owner of the branches and of the checked out branch. A
  failed check changes no file. `design publish` finishes after the branch check.
- The bytes of each file and its index entry (`git ls-files -s`) must be a
  recorded state or the HEAD state. No line end or space is changed for the
  compare with a recorded state.
- When one path differs, also by a space or a staged change, the driver changes
  and commits nothing. The record stays, and the files hold the gate and the
  publish.
- It removes only the temporary files of `temps`.
- The record stays while one of its files has a change that is not committed.
- With no record, the driver restores nothing.

The fix cycles and the CI record are in `stories['epic']` of `conductor.json`
(the virtual story `epic` of `epicstory`). `conductfix.handle` runs the model:
`fixed` renews the cycles and waits for the checked commit, `later` reads the
request again, `user` writes the problem and asks `epic-user`.

| Problem | Driver question | The answers |
|---|---|---|
| `design publish` or the sync was refused, the driver could not take a push of the user, a push or a read has no try left, the final request stays a draft that the driver does not want, or the epic worktree stayed dirty | `epic-publish` | `Try again` (recommended), or a free reply, runs the open part again. `Stop the flow` of the user stops the flow |
| The publish opened no pull request (for example, no `gh`, or a creation that still fails after the last try), and `flow.json` records no final request. With a recorded one, which can be open, the question is `epic-publish` | `epic-no-pr` | `Finish with no pull request` (recommended) makes the flow `done`, after the end of its live sessions and open questions. `Try again` publishes again. A publish by hand that recorded a request ends this question. A publish that did not end, and that started after the last publish of the conductor, ends it too. With no request tool after a create that has no record, the publish is an error, and the question is `epic-publish` |
| The checks of the final request failed, and the limit of the fix cycle is reached | `ci-failed` | `Try again` (recommended) renews the cycles and the CI record. `Stop the flow` stops the flow |
| The base conflicts with the epic branch, and the limit of the fix cycle is reached | `merge-conflict` | The same as `ci-failed` |
| The final request is closed, nothing proves its checks (`unavailable`, `unfinished`, `skip-refused`, `unknown`), the driver cannot prove the request ("The Proof of the Request"), or a merged request lacks a part ("A merged final request") | `epic-user` | The same options, but no recommendation: only the user can act. A problem of the class `ci` gives the action |

Each question has the response time `recovery` and the last deadline
`answer_wait`, also `epic-user`. So none of them holds the flow with no end.

The question is in the record field `epic` ({pr, ask}), not in `ask`. The field
`refused` keeps the question of the last publish with no try left, so a later
ask is the same. A timer
takes the recommended option one time for each question (the field `taken`).
When the same thing fails again, the conductor asks no second question: the
epic step ends with no result ("The end of a part with no reply"). While a
question waits, each pass reads the request again. When it can merge and the last
look is clean, the flow is `done` and the question is cancelled. A publish that has the last merge
(`flowdone.epic_published`) does not run again, also after a restart.

**Kill safety.** `publish` and `design merge` are journaled. `design publish` has
no journal: Git, the host and `epic.writes` ("A dirty epic worktree") hold its
state. Each pass reads `flow.json` again. A publish of the newest run that ended is
skipped, and a story that is `done` merges no more. The stage and the field `ci`
of the story change in one write. The result, the errors and the runner tries of
a commit are in `commits`, so a restart keeps them. The crash points of the last
look at the stories are `last-look.read` and `last-look.marked`. A start of a decision first looks for a decision that is
newer than the last one of the record. So a kill in each stage gives no second
publish, merge, decision or epic pull request. A publish records its request
directly after the creation. After a kill between the two, the next publish
finds the open request in the list.

The test-only variable `AUTOPILOT_END_STAGES=off` switches the end stages off
("Test-Only Hooks").

### The SIMPLE Stages

A SIMPLE flow is one plan, one run and one pull request, with no epic. The
same conductor runs it from its task or its plan file
to its publish (Story 15, `conductsimple.py` and `simpledecide.py`). It needs no
worker and no subagent. The user only answers the questions of the flow.

```
flow kind / flow start --kind simple ─► conductor ─► conductsimple.conduct: one pass, then POLL_S (2 s)

plan ─► explain ─► decide ─► run ─► publish ─► flow `done` ─► record `done`
 │         ▲          │        │        │
 │         │          │        │        └─ refused ─► driver question
 │         │          │        └─ failed ─► decision `run-failed` ─► no reply ─► one publish ─► flow `done`
 │         │          ├─ `Stop here` ─► the stop path
 │         │          └─ `Revise the plan` ─► decision `plan-change` ─► plan check ─┐
 │         └────────────────────────────────────────────────────────────────────────┘
 └─ the runner cannot use the plan ─► driver question
```
**Note:** the first five words of the long line are the stages of the story
record. One pass does one step. A new conductor continues at the stage of the
record. With `decide = 0`, the flow goes from `plan` to `decide` at once. A failed
run with no reply is published as the publish choice says. Then the flow ends.

**The virtual story.** The conductor keeps the flow as one story with the fixed
id `simple` (`simplestory.SIMPLE_ID`) in the `stories` of `conductor.json`. The
`steps` of `flow.json` stay empty. So the story code of an epic also serves this
flow: the prompts, the failed runs, the repairs and the change requests. A path
that reads `steps` uses `simplestory.step_of`, `worktree_of`, `story_ids` and
`of_story`. Texts for the user say `the flow`, never `story simple`.

| Stage | The conductor | Next stage |
|---|---|---|
| `plan` | A flow with a task gets one plan session in the flow repository, with the runner flags of `flow start`. Its prompts follow "The Story Stages". A flow with a plan file (`flow start --plan`) gets no session. Then `plan check` must give `ready` or `warnings` | `explain`, or `decide` with `decide = 0` |
| `explain` | Finds the place of the run (`AP place`), writes `plan-explain-<n>.md` and asks `Implement the plan now?` once | `decide` |
| `decide` | Waits for the answer and acts on it (the table below) | `run`, or `explain` for a new round |
| `run` | Starts `AP run` in the chosen place with the runner flags of the flow (`runcmd.start_simple_run`), and watches it as the run of a story: its prompts, a resume, a failed run (`run-failed`) | `publish` |
| `publish` | `AP publish` of the run that ended `done`, with the text of `simpleexplain.pr_body`, under the retry rule ("The publish and its request"). Then the flow is `done` | None: the record is `done` |

**The explanation.** The driver writes it with no model (`simpleexplain.py`, open
question 30). Reports for the user: see "Reports for the User" in `report.md`. The
file `<flow folder>/plan-explain-<n>.md` is the details file of the question. It
holds the full Overview and Context, each task with its files and all its steps, the
tests, the place of the run, the decisions made without the user, and the
Post-Completion as the actions of the user. A part that the plan does not have gives
one fixed line. Each round has the next number, so the user always reads the plan as
it is now. The driver keeps the plan of each round (`plan-round-<n>.md`), so the text
of round 2 and later names the parts that changed since the last explanation. A plan that
changes while the question is open gets a new text in the same question, with the same
places ("The Explanation of a Question"). The explanation links to the full plan.

The start of a plan session asks the runner for the parts that the user needs
(`plancmd.OWNER_PARTS`): the goal, the non-goals, today, after the change, the risks,
and a diagram when it helps. `plan check` does not require them.

**The explanation of a draft.** `qexplain.py` writes
`<flow folder>/draft-explain-<n>.md` for a draft of an epic or of a plan, with no
model: the same full text as for the finished file, with a link to the draft. It has
no part about the run. n is the number of the draft question.

**The implement question.** Its policy key is `decide`, and its options are the
usable places of `AP place`, then `Revise the plan` and `Stop here`. The reason
names the folder, the files that move there and a place that is not possible.

| Answer | The conductor |
|---|---|
| The recommended place (also the answer of the timer) | Starts the run with the `run_args` of this place. The record keeps the places of the question, so an answer means the place that the user saw |
| The other place | Starts the run there. The question has this option only when the place is usable |
| `Revise the plan` | One round. The text of the answer says what must change. With no text, a question asks for it. It has no recommendation and the response time `recovery`. With no reply, the round ends with no change and with a problem of the class `change`. One `plan-change` decision changes the plan, the plan check runs again, and the user gets a new explanation and a new question. The user can do this again and again. After the start of the run, only a change request changes the plan ("Changes of a Simple Flow") |
| `Stop here` | Runs the stop path. The flow log names the plan and the command `AP run --plan <plan>`, which runs it later |
| No answer (the question was cancelled) | Asks again: nobody agreed to the run |

In a round, the model can ask the user one question. A second question, no
answer or `Drop the change` ends the round with no change, and the implement
question comes again. No answer also writes the problem of the class `change`,
because nobody made the change that the user wanted. The next answer of the user
to the implement question solves it. An answer of the timer does not, so the
flow then ends `incomplete`.

**No implement question.** With `[timeouts] decide = 0` there is no explanation
and no question. The conductor takes the recommended place and writes one
decision `by auto` with the reason `decide = 0`. `flow next` shows it as a `⏩`
line. When no place can hold the run (`recommended: null`), one driver question
comes. The user corrects the checkout and replies.

**The driver questions.** Option 1 is always `Stop the flow`. It is never the
recommendation: the flow has one story and no other story can go on. The
recommendation is option 2 when it goes on with the flow. `ASKS` of
`conductstory`, `conductsimple` and `simpledecide` keeps it beside each question.
A timer takes it one time. After the same failure again, or with no reply to a
question with no recommendation, the flow ends `incomplete` ("The end of a part
with no reply"). Each question except `run-stopped` has the response time
`recovery` and the last deadline `answer_wait`. Only the answer `Stop the flow`
of the user stops the flow, and a free reply counts as option 2. The text is
fixed and holds ids only. The flow log has the problem.

| Question | Why | Option 2 | Recommended |
|---|---|---|---|
| `plan-start`, `run-start` | The session did not start, or a check of a rebuilt story refused the run | `Try again` | Yes |
| `plan`, `plan-file`, `plan-revise` | The runner cannot use the plan of the session, the given file or the revised plan; `plan` also for a lost plan session | `Plan again`: a new plan session starts from the task | When the flow has a task |
| `no-place` | No place can hold the run | `Try again`, or free text | Yes |
| `run-failed` | No decision start is left for the failed run | `Try again` | Yes |
| `run-budget` | The budget of the story (`story_decision_starts`, 40) is spent | `I resumed the run` | No |
| `run-stopped` | The user stopped the run. Option 3 is `Keep the flow paused`, and the question has no deadline | `I resumed the run` | No |
| `publish` | `AP publish` was refused or has no try left, or its request is closed, or merged without the commit | `Try again`: the publish gets new tries | Yes |

**The end.** The flow ends at the publish (open question 31): no CI wait and no
merge. A publish with a request needs its proof first ("The Proof of the
Request"): a publish with `proof_problem` is a failed try. The user merges the
request. Then the watchdog removes the worktree of the run and its branches ("The
Later Merge"), or `flow cleanup` does it by hand. The flow also ends with a push only, with no `gh` or
`glab`, and with no remote. A publish that fails with no network asks nothing,
and a later pass tries again. A temporary server error gets new tries first, and
only the last one asks. While a session of the flow is live, the close
waits for a later pass, with no second publish.

**The publish of a failed run** (`simpleend.publish_failed`). When a flow ends
with no reply, the driver publishes the work of its failed run one time. The
publish choice of the flow says how, and the driver never changes it.

| The run at the end of the flow | The conductor |
|---|---|
| `failed`, or stopped by the driver (at a prompt with no safe answer, or for a change request when the resume failed); choice `pr` | Pushes the branch and opens a draft request, or uses the open request of the branch. On a host with no drafts, it opens a normal request. Then the request gets the list of problems |
| The same; choice `push` | Pushes the branch |
| The same; choice `off`, or a branch with no commit of its own | Publishes nothing |
| Stopped by the owner, or no run | Publishes nothing |
| A run that the owner started before the end | The flow does not end. The conductor follows this run |

- This publish follows the retry rule ("The publish and its request"), and a
  wait holds the end of the flow. It has its own check (`unpublished`): `pr`
  needs the URL of the request, and `push` needs the pushed branch.
- With no try left, its problem stays open, and the flow ends. The action names
  `AP publish <session>` and the branch that has the work.
- The flow is `done` and `incomplete`. `AP resume <session>` opens it again ("How
  an ended flow opens again"). A later publish of the done run solves the
  problems of the flow, except the class `change`.

**The list of problems in the request** (`finalpr.py`). Before the end of a SIMPLE flow or an epic,
the driver writes the open problems of the flow into its request. `flowend.settle` calls it.

```
end of the flow ─┬─ a problem is open ─► marked part at the top ─► draft ─┬─► flow `done`
                 └─ no problem ─► ready ─► the marked part goes ──────────┘
```
**Note:** the driver does the lower line only for a request that it marked at an earlier
end. Each other request needs no read of the host then.

The marked part stands between `<!-- autopilot:problems -->` and `<!-- /autopilot:problems -->`.
It starts with `Do not merge yet`. For each open problem it has the story or the check, the
reason, the tries, the stories that wait for it and the action of the owner. It has at most 8000
characters. The driver removes each secret, and it keeps all the other text of the request.

The marked part holds no local data (`localpath.private`). The problem record and the report keep
the full values.

| The text of a problem | In the marked part |
|---|---|
| An absolute path: the state folder, the home folder, the repository, a worktree, a Windows path, a `file://` URL and each other one | `<local path>` |
| Another URL, and a relative path | As it is |
| A problem of the class `worktree` | The reason, the number of the files (`dirty_files`) and a fixed action: `commit or remove the files in the epic worktree (the report of the flow lists them)`. When `git status` fails: `make git status work in the epic worktree (the report of the flow says where it is)`. No file name and no path |

| The request at the end | The driver |
|---|---|
| Open, and a problem is open | Writes the marked part, then makes the request a draft (`gh pr ready --undo`, `glab mr update --draft`) |
| Open, with a marked part, and no problem | Marks the request ready, then removes the part. A draft that the user or the done run asked for stays a draft |
| On a host or with a tool that has no drafts | Keeps a normal request with the marked part |
| A draft that a person marked ready, and a problem is open | Changes nothing |
| Merged or closed | Changes nothing |

- The field `final` of `flow.json` has the `url` of the request and its `state`: `draft`,
  `no-drafts`, `ready` (a person did it), or no value while the writes go on.
- Each try follows the retry rule of a publish, and a wait holds the end of the flow. After the
  last try, the driver writes one problem (`publish:<subject>:final-<n>`), and the flow ends.
  This problem alone never makes a draft.
- The driver uses the API of the host for the text, with the login of `gh` or `glab`.
- After the end of the flow, the driver writes nothing in the request. It only reads if the
  request is merged ("The Later Merge").

**No runner gate.** The flow uses only the plan mode and the run of the runner.
So a runner that is too old for an epic still runs it.

**Kill safety.** Each stage finds its earlier work first:

- `plan` and `run` look for a session of the flow that the record does not name.
  `run` also looks for an open new-worktree journal.
- `run` finishes the start of a run that the record names and that has no supervisor.
  It reads the final request first ("How an ended flow opens again").
- `explain` looks for the question with the same text and the same details file.
- `publish` looks for the publish in `flow.json` and in the log of the run session.

So a kill in each stage gives no second plan session, question, run or publish.
A kill after the publish and before the close leaves the flow `active` with a
`publish`. The watchdog starts the conductor again. It does what is left of the
writes on the request, and it closes the flow.

### The Terminal Flow

A terminal can watch a flow in place of a chat (`termcmd.py`, `termwatch.py`).
It asks the same questions from the same queue, beside the same conductor. It
makes no model call. `autopilot` is the launcher ("Code Layout").

| Command | Use |
|---|---|
| `autopilot flow start --watch --task TEXT` | Start a flow and watch it. The first question is the triage |
| `autopilot flow start --watch --task TEXT --plan FILE` | The same for a plan file: kind `simple`, stage `plan`, no triage |
| `autopilot flow watch --flow ID` | Watch a flow that exists, also one that a chat started |

```
typed line ─► reader thread ─┐     ┌─ poll thread ◄── flow_next ◄── queue, sessions, lease
                             ▼     ▼
                         one event queue
                                │
                                ▼
            screen ◄─────── main loop ───────► question shown, the answer, the triage
```
**Note:** only the main loop prints and answers, one event at a time. So the
watch goes on while the terminal waits for a reply.

**The poll.** The poll thread calls `flowwatch.flow_next` again and again in
this process. The first call returns at once. Each later call waits up to
`AUTOPILOT_TERM_POLL_S` (30 s) and looks at the flow each second. What ends a
`flow next` ends this call at once, and routine updates wait in the same way
("Grouped Updates"). After a report, the next call waits until the main loop
handled the report.

**The lease.** A terminal holds the same watcher lease as a chat
(`flows/<flow>/watcher.json`, `termlease.py`).

| Rule | Detail |
|---|---|
| Owner | `terminal:<pid>`. The lease has no tab and no agent, so no wake line is typed into the terminal |
| `flow.json` | A terminal never writes `owner`, `tab` or `agent`, and it records no account of a chat. The chat of the flow stays in charge |
| Attach | The first call takes the lease from each holder at once. One line names a live one. The older watcher stops at its next check, at most 1 s later. Of two terminals, the newer one wins |
| Same lease | Two leases are the same when the `pid` and the `owner` are equal (`same_lease`) |
| Later calls (`keep`) | They never take the lease back. When another watcher took it, also one that ended since, the call returns `TAKEN` and writes nothing |
| A chat or a terminal takes over | The terminal says who has the flow and names `autopilot flow watch --flow <flow>`. It polls no more, answers nothing and ends |
| A terminal takes over from a chat | `flow next` prints `a newer watch took over` and then `flow <flow>: a terminal (terminal:<pid>) watches it now. Stop the watch loop here.`, with the command that takes the flow back. `--json` has no second line |
| After the watch | The idle wake-up brings the line to the chat of the flow ("The Idle Wake-up"). A flow of `flow start --watch` has no chat: the desktop notification names `autopilot flow watch` |
| A usage limit resets | The terminal prints one `WAKE` line. It does not take the wake-up, because only a chat can do its work. So the watchdog still sends the line to the chat, or the notification |
| `flow wake --fire` in a shell | With no chat id, after a terminal watch, it records no chat and no wake target. So the shell of the user gets no wake line |

**The end of a call.** `flow_next` takes an optional `stop` (a
`threading.Event`). The call looks at it in each turn of its loop, and again
under `watcher.lock` before it writes. When `stop` is set, the call returns
`None`. It writes no lease, no report and no cursor. For each end, the main
thread sets `stop`, joins the poll thread and then ends the lease, but only its
own one. So a late call cannot undo the takeover of a chat. A report that still
waits in the event queue then prints its news, because its cursors moved already.

**A question.** The terminal prints the text of `question shown`, with the
recommended answer and the time of the default. The timer starts then, not
before. A typed line goes to the question that was on the screen when the user
typed it, never to the next one. Each line carries its question, and a
half-typed line goes away before another question is printed (not on Windows).
Each `AP` command of a text becomes an `autopilot` command.

| What happens | The terminal |
|---|---|
| The reply is clear | Sends it as an answer by `user`, after a look at the lease |
| The reply is not clear | Says why and prints the question again. `wait` gives more time |
| No reply until the deadline | Clears the prompt, prints the answer that the queue took, and goes on |
| The question is answered already | Prints one line. The log keeps one answer |
| No question is open, or another one is open now | Says so and does not use the line |
| The input ends | Says so and goes on. A question with a default takes its recommended answer |

**The triage.** `termwatch.triage_step` asks the question of "Start the Flow" in
`orchestrator.md`. It recommends one story, because no model judges the task.
The triage items of the queue are the only record:

| In the queue | The step |
|---|---|
| No triage item | Adds the question |
| An open item | Shows it |
| An item with an answer, and the flow is `pending` | Records the kind once. The answer can come from the terminal, from a chat or from the deadline |
| An answer for an epic that the runner cannot start | Prints the refusal and ends. The flow stays `pending`. The next `flow watch` asks nothing new: it tries the kind again |

After a refusal, repair the cause and run `flow watch` again, or run
`autopilot flow kind --flow <flow> --kind simple`.

**The final report.** A flow that is `done` or `stopped` ends the watch with its
report. `reportgroup.text` makes the whole text. The options `--text` and `--group`
of the command `report` print the text of the same function, so the terminal and
the command give the same report. It is a fixed template with no model call
(`termreport.render`), so it is not an "explain and summarize" report. The explanation in part 3
is a saved text ("The Report Model"). The report keeps the
content rules of the final report and has the same order:

```
Title ─► Result ─► Owner actions ─► Pull request, worktree, account changes, limit waits
      ─► 1. Decided without you ─► 2. Problems ─► 3. Goal and what was done
      ─► Decision models ─► Backlog items added ─► 4. Open items
```
**Note:** the text is Markdown in the layout of `report.md`. The result and the
actions of the user come first, and parts 1 and 2 are tables. The commit count is
the saved one (`report_git`), so it stays after the clean-up. Part 3 has the
explanation, the stories, the tasks and the review steps with their models, the draft state with its
reason, the conflicts, the CI retries, the checks, the side tasks, the runs with no
external review, the required items and the clean-up. The last part has the open items.

An open item comes from one of these rules, and it repeats no problem and no owner
action:

| Open item | When |
|---|---|
| A task that did not end | Its story is not done, and no later run of the story is done |
| The last error of a failed session | Its story is not done, and no later session of the story did its work. A decision model and a report model do not count |
| A session that is still alive | Always |
| A session that an account change left `blocked`, `held`, `failed` or `long-limit` | Its story is not done, and no later session did its work. The line has the whole step of the user |
| A side task | It is `running`, or it is `ended` and its result is not handled |
| A pending backlog item | Always |

One to three next steps follow the open items. With no open item, the part says
"None." and gives one next step.

See "Reports for the User" in `report.md`. The watch then marks its own flow as
reported, and no other one.

An epic can end with a `failed` or `blocked` story. The flow is then `done` and
`incomplete`, and its final request is a draft ("The epic step"). The report ends
with the stories that are not done and the command that queues a story again.
While a session of the flow is live, the watch goes on.

**The group of a flow.** Flows of one repository that ran in the same time make one
group, also when only a third flow links two of them (`flowgroup.members`):

```
flow A  ├──────────┤                      one group: A, B and C
flow B          ├──────────┤
flow C                  ├──────┤
flow D                               ├─────┤     a second group: only D
```
**Note:** each line is the run time of one flow. A and C do not overlap, but B
overlaps both.

| Fact of a flow | Rule |
|---|---|
| The repository | The common Git folder of `flow.json`. A flow with no readable `flow.json` takes it from the mirror or from its sessions |
| Start | `created`, else the start of the first session. A flow that was opened again keeps its first start |
| End | The saved end of a `done`, `stopped` or `paused` flow. A flow that runs ends now. Each other flow ends at the last work of a claim or a session. A watch does not count |
| No saved time | The flow joins no group |
| It runs | It has a live session, a live conductor or an open question. Or it has work left, and its last work is less than 24 hours old. A saved `done`, `stopped` or `paused` wins: such a flow does not run, also while its conductor still lives |

| Text | What it has |
|---|---|
| `--text` | The report of the named flow. One line below the result names the other flows of the group that still run |
| `--group` | The report of each flow of the group that does not run, the oldest first, with a line `---` between two reports. The last line names the flows that still run |
| The end of a watch | The text of `--group` when the group has more flows and none of the other ones runs, else the text of `--text` (`flowgroup.is_whole`) |
| A flow whose records cannot make a report | One short line with its id and the command that shows it. The other reports go on |

The lost records of each flow of the repository come back from the mirror first.
Only the flow that the user names gets `endpass.look`, because that can start a
process that publishes work. Nothing starts for the other flows.

**The limits.** A typed line is only an answer. For all other work, use a second
terminal or a chat:

| To do this | Command |
|---|---|
| Change the work | `autopilot change add --flow <flow> --text "..."` |
| Push only, or open a draft | `autopilot flow publish-choice --flow <flow> --mode push`, or `--draft` |
| Stop the flow | `autopilot flow stop --flow <flow>` |
| Move the runs to another account | Open the flow in a chat: a terminal records no account, so nothing sees the change |

| Exit code | End of the watch |
|---|---|
| 0 | The flow is `done` and `complete`; `Ctrl+C`; a chat or another terminal took over |
| 1 | The flow is `stopped`; the flow is `done` and `incomplete`; the epic cannot start; the work of an epic ended with a story that is not done; an error, as one JSON line |

`Ctrl+C` ends the watch only. The flow goes on, but a `pending` flow waits for
its kind. The terminal prints the command that watches the flow again.

### The State Mirror

The driver copies the records of each flow and session into
`<git common dir>/autopilot-mirror/`, with the layout of the state folder
(`mirror.py`). A lost state folder then comes back from the Git folder
("A Lost State Folder" in `recovery.md`).

| Folder | Mirrored |
|---|---|
| `flows/<flow>/` | `flow.json`, `questions/`, `decisions.jsonl`, `backlog.json`, `ops/`, `seen.json`, `accepted-design.md`, `backlog/`, `wake.json`, `conductor.json`, `changes.jsonl`, `side.json` (the record of the side tasks: the brief and the result stay in the state folder), `epic-explain.md`, `epic-seen.md` (the epic as the owner saw it last), each `plan-explain-<n>.md` and `plan-round-<n>.md` (the plan of a round and its explanation), each `draft-explain-<n>.md`, each `blocked-<n>.md` (the details of the question of a `blocked` item), `pr-body.md`, `retry.json` (the tries of each step), `explanation.md` (the text of the report model), `bus.json` (the facts that are in the log of the message bus), each `decisions/<id>/` folder of a decision model (`job.md`, `out/result.json`, `decision.json`, `starts.json`, `replaced.json`), each `changes/<id>/` folder (the plan of each story before the change) and each `merges/<id>/` folder (`merge.json` and `files/`: the saved work of an open merge) |
| `sessions/<id>/` | `session.json`, `state.json`, `decisions.jsonl`, `guard.json`, `switch.json`, `chat-account.json`, `owner-stop.json` (a stop of the owner), `ops/` |

Leases, locks and the `watchdog/` folder are not mirrored. `cli` imports `mirror`, which puts its
functions into the hooks of `common`: `on_written` (after `atomic_write`),
`on_appended` (after `append_jsonl`), `on_removed` (before the driver
deletes a journal or a session folder), `on_missing` (a flow or session
folder with no `flow.json` or `session.json`), `on_lost` (one mirrored file
that is gone while its folder keeps that file, such as `retry.json`: the driver
restores this file only, under the restore lock) and `on_listed` (before a read
of each file of one subfolder, such as `questions/`: each lost file of it comes
back, the flow log first, so a lost stop answer of the user still counts). The
restore of a log holds its append lock, so it writes over no new line. `common`
and `journal` never import `mirror`. A line of a log is appended to the mirror log, so a new
short log never replaces the long one. A mirror error never fails the
state write.

A lost `decisions.jsonl` comes back before `retry` reads the problem notes and
before `common.log_decision` appends a line. So a new line never starts a new
log without the old lines. The log then gets one `recovery` note.

The `decision.json` of one decision can be missing or damaged while `flow.json`
exists. `decidelost` then calls `mirror.restore_record`, when the tries of the
read are spent. It takes the lock of the decision, then the restore lock, and
reads the record again there. It uses only a copy that is a valid record of the
same decision, and it keeps a damaged file as `decision.json.damaged`. It
replaces no readable record, and no file after an access error. The flow log gets
one `recovery` note.

### A Loss Under a Live Run

About once a second the supervisor checks `session.json`, `output.log`, the
`flow.json` of its flow, and the folders that it runs in
(`supervisor/survive.py`).

| Loss | What the supervisor does |
|---|---|
| State records | The runner keeps running. The records come back from the mirror, else the supervisor writes its session records from memory. It makes `inbox/` again, opens `output.log` again and writes the shims again when they are gone. It reports one `state-restored` event. |
| State folder that cannot be written again | It stops the runner and sets `failed`. |
| Worktree | It reports at once, stops the runner, sets `failed`, logs a `recovery` decision and starts no new attempt. |

After the run ends, the supervisor works in the common Git folder, so
Windows can remove the worktree.

A blocked `wait`, `next`, `flow next` or `question wait` also goes on after a
loss: it restores the records from the mirror and writes its lease again.

### Test-Only Hooks

Sixteen environment variables exist for the tests only. They are not user
settings: no `SKILL.md`, no `--help` text and no config template names
them.

| Variable | What the tests use it for |
|---|---|
| `AUTOPILOT_CRASH_AT=<point>` | End the process with `os._exit(137)` at the crash point `<point>`, like a SIGKILL: no `finally` block runs and no lock is released. The points are `<kind>.begin`, `<kind>.<step>.before`, `<kind>.<step>.done`, `<kind>.end` and `<kind>.closed` (`journal.crash_points`), `state-write.tmp`, `state-write.renamed`, `event.logged`, `inbox.sending`, `inbox.sent`, `inbox.receipt`, `design-publish.writing` (the first backlog file of `design publish` is written), `design-publish.landed` (the backlog files are written, not committed), `design-publish.moving`, `design-publish.moved`, `design-publish.pushed`, `design-publish.opened`, `creation.intent` (the intent of a worktree is saved, Git did not run), `creation.made` (Git ran, the fact is not saved), `creation.pushing` and `creation.pushed` (the same two points of a push), `rebuild.recorded` (the new `flow.json` is there, `made-intent.json` too), `epic-sync.merged`, `epic-sync.pushed`, `cicommit.intent` (the request for a CI job is saved, not sent), `cicommit.requested` (it is sent, its answer is not saved), `last-look.read` (the last read of a story with no proof is stored, its mark is not), `last-look.marked` (the mark is there, the merge did not start), `retry.pending` (a problem note is saved in `retry.json`, not in the flow log), `retry.noted` (the note is in the log, its pending mark is still there), `bus.posted` (a fact is in the log of the message bus, `bus.json` does not say it), `bus.overlap` (the two overlap messages are in the log, `overlap.json` does not say it), `change.revised`, `change.committed`, `change.resumed` ("Change Requests"), `resume.carry.file`, `watchdog.restart.decided` (the restart is counted, the child is not started), `watchdog.restart.done` (the child ended) and `proc.<label>.started`: `proc.worktree-add.started`, `proc.pr-create.started`, `proc.supervisor.started`, in the watchdog `proc.resume.started` and, in the supervisor, `proc.runner.spawned` (its pid is not saved yet) and `proc.runner.started` (the child keeps running). |
| `AUTOPILOT_LOCK_STALE=<seconds>` | The stale time of `file_lock` for a call that gives none, so the next run takes over the locks of a killed run at once. A caller that gives a stale time keeps it. This is the only variable for the stale time. |
| `AUTOPILOT_LOGIN_CHECK_S=<seconds>` | The time from one login status check to the next in a login pause. |
| `AUTOPILOT_AGENT_WAIT_S=<seconds>` | It replaces `agent_wait`, because `[limits]` accepts no wait below 1 minute ("The Hung Agent"). `supervisor/hang.py` reads it. |
| `AUTOPILOT_AGENT_EXIT_WAIT_S=<seconds>` | It replaces `agent_exit_wait` in the same way. |
| `AUTOPILOT_HOLD_S=<seconds>` | How long `flow next` holds routine updates back. |
| `AUTOPILOT_FLOW_POLL_S=<seconds>` | The time from one check of a `flow next` call to the next (default 1 s). `flowwatch.py` reads it. |
| `AUTOPILOT_TERM_POLL_S=<seconds>` | The longest time of one `flow_next` call of a terminal watcher (default 30 s). `termwatch.py` reads it. |
| `AUTOPILOT_CI_POLL_S=<seconds>` | The time from one lookup of CI checks to the next. |
| `AUTOPILOT_CI_NONE_S=<seconds>` | How long a CI wait waits for the first check before it has the result `none`. |
| `AUTOPILOT_END_STAGES=off` | The conductor runs no end stage (publish, CI wait, merge): a story stays in the stage `ran`, and a simple flow in the stage `publish`. It works for a state root in a temp folder only. `tests/autopilot_fence.py` sets it for every test and every child process; a test of the end stages removes it. |
| `AUTOPILOT_MIRROR_FENCE=<folder>` | The driver reads and writes a state mirror only in a Git folder below `<folder>`. `tests/autopilot_fence.py` sets it to an empty folder, so the mirror is off; the mirror and kill tests set it to the folder of their temporary repository. The runner environment sets it too. |
| `AUTOPILOT_NET_CHECK=<on or off>` | The fixed result of the network check, with no connection: `on` means that the check passes, `off` that it fails. With no value, the real check runs. `tests/autopilot_fence.py` sets `on` for every test and every child process. |
| `AUTOPILOT_REPORT_MODEL=off` | No report model starts. It works for a state root in a temp folder only. `tests/autopilot_fence.py` sets it for every test and every child process; a test with a fake `claude` removes it. |
| `AUTOPILOT_REPORT_ADMIN_ROOT=<folder>` | The driver looks for the administrator settings of Claude Code below `<folder>` (`system/`, `preferences/`, `registry`), and not on this computer. It works for a state root in a temp folder only. |
| `AUTOPILOT_WATCHDOG=off` | The driver starts no watchdog, and it makes, changes and removes no user job of it. `tests/autopilot_fence.py` sets it for every test and every child process. A state root in a temp folder gets no watchdog either, with or without this variable. With this variable, a watchdog process works on a state root in a temp folder only. |

The kill matrix (`tests/test_autopilot_kill.py`) runs the real CLI with
each crash point. It checks that the state is sound, runs the command
again with no kill, and compares the end state with a run that had no kill.
For a `proc.<label>.started` point it runs the command again in two ways:
at once while the orphan child still runs (a slow fake `git` or `gh`), and
after the child ended. It stops the orphan children at the end of each case.

### Add a Journaled Operation

Stories 6, 7 and 9 use the journal for the account switch, the session
carry and the wake-up arming. To add an operation:

1. Declare its `STEPS` tuple. Give each step one side effect.
2. Get the folder with `journal.ops_dir(flow=...)` or `journal.ops_dir(sdir=...)`.
3. Take `journal.op_lock(folder, kind, key)` before the first journal lookup.
   Take `git_lock` only inside it.
4. Call `journal.begin(folder, kind, key, params=..., steps=STEPS)`. Put in
   `params` only the values that name the operation. Store other values with
   `j.store(...)`. Give a `reconcile` function when an older run with other
   `params` can have marked steps.
5. Run each step with `j.step(name, do=..., check=...)`. `check` returns
   data when the side effect is there, `None` when it is not, and raises
   when it cannot tell. Start a child that must finish its work after a kill
   with `common.run_quiet(argv, label=...)` inside `do`: the journal stores
   its pid, and a rerun waits for it before `check`.
6. Put `j.op_id` into the visible result. The step that writes the result
   first looks for that `op_id`.
7. Call `j.finish()` inside the lock.
8. Add the operation to the kill matrix with `journal.crash_points(kind, STEPS)`.

## Pause and Resume a Flow

`flow pause` and `flow stop` hold a flow, and `flow resume` continues it. All three keep the flow
ID, the epic, the branches, the worktrees, the plans and the decision log. `flow pause` and
`flow resume` need CLI 1.3.0. [control.md](control.md), "Pause and Resume a Flow", gives the rules
of the chat.

```
active ─ flow pause ─► pausing ── no runner, no Git command ──► paused ──┐
active ─ flow stop ──► stopping ─ no claim, no runner, no Git ─► stopped ─┤
   ▲                                                                      │
   └──────────────────────────── flow resume ─────────────────────────────┘
```
**Note:** `pausing`, `paused`, `stopping` and `stopped` are held states. Nothing restarts, moves
or wakes a held flow. Only `flow resume` opens it. A `stopped` flow gets only the report line
("The Report Line").

### The Pause

| Part | Rule |
|---|---|
| Start | Only an `active` flow. One write sets `halt` of `flow.json` (kind, time, author, reason and sessions) and the state `pausing`. The sessions are the live runner sessions, with no decision model and no report model, and the stopped runs that a batch of change requests holds |
| Point | The conductor record saves `halt_point`: the stage and step of the flow, and the stage of each story |
| Runners | Each live runner session gets a stop after its task, with the pause mark. It stops after its current task (during a review, the current review round). A runner that waits stops at once: for an answer, a usage limit, a login, the network or a restart. It keeps the open prompt |
| `paused` | `flow next`, `flow status`, the conductor and `flow resume` check it, and they send a missing stop request again. The flow stays `pausing` while a runner session lives, a command holds `git.lock`, or a create of a request that a kill left still runs |
| No new work | No new runner, story or side task starts, and the conductor process ends. A running side task can end, and `side done` records it |
| Kept | The open questions (no timer ends one), the change requests and batches, and the side tasks |
| Stop | `flow stop` turns a pause into a stop. The sessions of the pause stay in `halt` |

**Note:** a pause discards no work and cancels no question.

### The Resume

```
refusals ─► `superseded`, `resuming` ─► conductor record ─► questions ─► `active`
        ─► resume the sessions ─► start the conductor ─► remove `resuming`
```
**Note:** each write repeats without harm. After a kill, the same command does the steps that are
left.

A refusal writes nothing. `flow resume` refuses in these cases:

- The flow is `done`, or it is still `pausing` or `stopping`.
- The flow is not held. An `active` flow with the mark `resuming` is the one exception: the command
  completes a resume that a kill stopped.
- Another flow took over the flow, or owns one of its branches ("Take Over an Epic").
- The final request is merged, or the driver cannot read it now.
- The integration branch of an epic is gone.
- An old conductor of the held flow still works. Run the command again.

| Step | What it writes |
|---|---|
| 1 | `superseded` of `flow.json`: the ids of the answers that count no more (cancelled questions, stop answers, `Keep the flow paused`, a rejected draft, a design review that is not `yes`). `resuming`: the sessions of `halt` |
| 2 | `conductor.json`: the point of `halt_point` again, `running` (a record that was `done` stays `done`), the restart counts and the timer marks start again. It forgets each superseded question, so the conductor asks it again. A rebuilt flow with no record gets one first |
| 3 | A new question for each decision whose answer counts no more, and new tries of the end pass |
| 4 | Each open question counts its times from now |
| 5 | The watchdog, then, under `git.lock`, `flow.json`: `active` and `reopened`, with no `stop`, `result`, `reported` or `cleanup` |
| 6 | The sessions of `resuming` |

**Note:** step 5 opens the flow. A stop or a pause that comes during a resume wins: the flow stays
held.

**The sessions.** Each stopped or lost runner session of `resuming` goes on one time, as with
`AP resume`, with a new session ID. A flow that an older CLI stopped has no list. Its sessions are
the runner sessions that ended `stopped` at or after the stop.

- These sessions do not go on: one that the user stopped with `AP stop`, one that a newer session
  replaced, and a decision model.
- A session of a `done`, `failed` or `blocked` story does not go on.
- A session that a batch of change requests owns does not go on: the batch resumes it. One case is
  different: a pause cut a task of the batch. Then the session goes on here.
- Before the resume, the folder of the session must be a worktree of the flow repository, on the
  recorded branch. The driver makes a removed worktree again from its branch, also the epic one.
- Each check of `AP resume` stays. A refusal is in `refused_sessions`, and it changes no file of
  the run folder.
- A busy session stays in `resuming`. The conductor tries it on each pass, and it runs no stage
  until `resuming` is empty.
- The command discards no uncommitted change. `changed_worktrees` lists each worktree that has one.
- A refused change request and a stopped side task do not start again. `refused_changes` and
  `stopped_side_tasks` list them.

## The Final Pull Request

Each flow with the publish choice `pr` has one final request. An epic has the request
of `epic/<slug>` into its base. A SIMPLE flow has the request of its run branch. After that, a
newer run on another branch opens no request: the publish names the recorded one, and the
owner puts the work into its branch. A request of the new branch that the owner opened on the
host is used.

Before its create, a SIMPLE flow saves the branch and the repository (`final_create` of
`flow.json`, with no login). A kill can leave a request that the flow did not record. A run on
another branch, or with another push URL, then looks that branch up in that repository and records
its request. When the lookup fails, no request opens.

```
pushed commit ─► guarded create ─► read the recorded request ─┬─ open: use it
                                                              ├─ none: create it
                                                              └─ closed, or merged without
                                                                 the commit: no new one
      ─► record it with an empty proof ─► read it again ─► save the proof ─► flow `done`
```
**Note:** each path that can create the request uses this order. With no proof, the flow is
not `done`, also after a kill.

`flow pause` and `flow stop` do not end while a create runs. `flow resume` uses the same request
again, and it refuses a flow with a merged one ("Pause and Resume a Flow").

| Part | Rule |
|---|---|
| Record | `requests[<branch>]` of `flow.json`, and `epic.pr` (an epic) or `publish` (a SIMPLE flow) |
| Paths | `design publish` (by hand and by the conductor), the request from the pushed commits of a dirty epic worktree, and the publish of a run with no story of a SIMPLE flow (also by hand) |
| Create | Inside `prhost.final_request`: one create at a time, after a create that a kill left at work ("The final request" in "Kill Safety"). `flow stop` and `flow pause` do not end while that create runs |
| Closed or merged | "The publish and its request": the owner acts on the host, not with a publish by hand. The epic gate reads a merged epic request first ("A merged final request") |

A story request is not a final request. Its publish by hand keeps its rules.

**The base.** An epic goes into the base that the owner chose at the start. A SIMPLE
flow has two cases:

| The run branch | Base of the request | `--base` |
|---|---|---|
| Not the `base_branch` of the flow | The `base_branch` of the flow. It must be on the remote | Another branch is refused |
| The `base_branch` of the flow (a run on the feature branch where the flow started) | `--base`, else the branch that the run branch was made from. When that is not on the remote, the default branch | Accepted |

**Note:** each row is one place of the run.

The branch that the run branch was made from is its name in the reflog, without `refs/heads/`
or the remote prefix. The own remote branch of the run branch is not a source, so the default
branch is then the base.

### The Proof of the Request

`prhost.proof` reads the request one time. It gives a proof only when all four are true:

1. The request is open or merged.
2. It goes into the recorded base.
3. Its head is the checked commit: the pushed commit. An epic also accepts the older head of
   a merged request when only the merges of the base came after it (the base merges of the
   gate): each commit after that head is a merge commit or a commit of the base on the remote,
   and a trial merge of the checked commit into that base changes no file (Git 2.38 or later).
   A base that cannot be read is a failed read. The head of a merged request never moves.
4. Its head has the `merged_sha` of each `done` story. A `done` story with no
   `merged_sha` gives no proof.

The proof is `{url, base, head, stories}`. It is `epic.proof` of an epic and
`publish.proof` of a SIMPLE flow. A SIMPLE flow has no stories, so its proof
checks the first three.

```
save the request with an empty proof ─► prhost.proof ─┬─ proof ─────────► save it
                                                      ├─ failed read ───► wait, try again
                                                      ├─ open, older head ► wait, try again
                                                      └─ does not agree ► a problem for the owner
```
**Note:** an older head is an ancestor of the pushed commit. The host can show it for a
short time after a push. A merged request with an older head does not wait: it gives a proof
(rule 3) or a problem for the owner.

| Reader | With no proof |
|---|---|
| `publish_epic` and `push_run` | The result has `proof_problem`. A SIMPLE publish logs no `published` line and does not close the flow |
| `conductepic.open_request` and `conductsimple.publish_run` | A failed try of the retry rule ("The publish and its request"): a temporary error gets new tries. After the last one, or at once for another result, a question: `epic-user` with a text about the proof, or `publish` |
| `conductepicend.ready` | It reads the proof again in the last look before the end ("The epic step"). While a live session or a write that waits holds the end, the next read comes 60 seconds later. A failed read or an older head is a failed try of the retry rule: it waits for the delay, and after the last try it asks `epic-user`. Another result asks `epic-user` at once |
| `mergedrequest.look` | It reads the proof of a merged epic request with no other missing part, also of a newer merged one. The checked commit is the local head of the epic branch, or the merged head when that one comes after it ("A merged final request"). A temporary error is a failed read. Another result is the missing part "later work" |
| `flowdone.publish_done`, `epic_published` and `close_epic` | False: the flow is not finished, also after a kill. `close_epic` is also false with a proof while an open flow has a conductor record that did not end |

**Note:** a failed read and an older head count as temporary errors (`prhost.temporary`).
A record with no `proof` field, of an older version, keeps its old rule.

### A Run With No Request

A SIMPLE flow with the publish choice `push` or `off`, and a run on the base branch, have
no request. With no remote, no `gh` or `glab`, or a host with no support, the driver opens
no request. For a SIMPLE flow, `publish` then saves `no_request` of `flow.json`
(`branch`, `mode`, `reason`, `step`), and the final report gives it. A recorded request
removes it. An epic with no request is not `complete`.

### Take Over an Epic

`flow rebuild --take-over` lets a new flow continue the integration branch of an old one
(`rebuild.py`). "Take Over an Epic" in `recovery.md` gives the steps of the chat. The
new flow keeps the same final request. It never makes a second integration branch.

```
find the old flow ─► owner rules ─► read the design, the stories, the base and the request
      ─► take the locks ─► check again ─► `taken_over` and `moved` ─► copy the creation records
      ─► story marks ─► epic mark ─► new flow.json
```
**Note:** each read comes before the first write. So a refusal changes nothing.

| Part | Rule |
|---|---|
| Old flow | The record with `taken_over` equal to the new ID (a second call after a kill), else the owner of the epic branch. An owner with no record: the flow that it takes over, so only that owner can go on |
| Owner rules | Paused or stopped needs `--take-over`. Each other old flow with a record is refused. An owner with no record does not block |
| Old create | A live create in the journal `final-request` of the old flow, or an unreadable journal, refuses |
| First own commit | On the first-parent line of the epic branch, with no merge commit: the commit of `design start` at or after the add of the design, else the add. The story merges come from this commit on |
| Base | `--base`, else the base of the old record, else the one base of all requests of the branch. A `--base` that differs from the old record or from an open request is refused. The base is a local branch and no `epic/` branch. The current branch is no default |
| Request | The recorded one (`requests` or `epic.pr`), else a request of the host whose head has the first own commit: an open one first, else the newest. A head that the repository does not have comes from `refs/pull/<n>/head` or `refs/merge-requests/<n>/head` of the remote; a failed fetch refuses. A request with no head refuses too, and so does a head that moved before the fetch, and a head that Git cannot compare with the first own commit |
| Locks | The epic lock of the repository, `git.lock` of the old flow and each story publish lock of it, with no wait |
| Moved places | The old record gets the list `moved` in the same write as `taken_over`: `git_dir`, `branch` and `folder` of the epic branch and of each story branch that the new flow takes. `folder` is the worktree of the branch now, or the recorded one when it is gone. Each other branch stays with the old flow |
| Creation records | The new flow gets a copy of the entries of the moved branches ("The Creation Records"). They wait in `made-intent.json` of its folder, because the epic worktree is made before the new `flow.json` |

**Note:** an unreadable host, or a base that is not certain, writes nothing.

With a request found, the new `flow.json` has it in `requests` (with its `source`:
`record`, `mirror` or `host`), and `epic.pr`, an empty `epic.proof` and `published_all`
False. So the new flow publishes and proves it again. A kill in the transfer is completed by
the next call with the same new ID.

**The owner check.** `steps.owner_problem` refuses each write of a flow that has
`taken_over`, or whose epic branch or open story branch has another owner. Each caller
reads it while it holds `git_lock`, which the takeover holds too:

| Caller | Refused |
|---|---|
| `flow resume` | The resume. It reads it first with no lock, and again under `git_lock` for the write of `active`. The steps between hold no `git_lock`: the queue sweep can finish an answer, which takes an operation lock |
| `design worktree`, `design merge`, `design publish`, the base merge (`epicsync`) | The command |
| The request from the pushed commits and the text of the request (`finalpr`) | The write on the host |
| `publish` of a story | The publish. It takes `git_lock`, then the publish lock, and checks |
| `flow cleanup`, `side clean`, the clean-up of a story | The clean-up |

## The Completed Epic

The runner moves a finished plan to `completed/`. `design publish` does the same
with a finished epic (`designmove.py`), on `epic/<slug>` and before the push. So
the final pull request brings the move to the base branch.

```
docs/designs/<file>.md ──► git mv ──► docs/designs/completed/<file>.md
                                        │
         correct the links ──► one commit ──► the new path in flow.json ──► push
```
**Note:** one commit holds the move and the new links. Then the flow records the
new path.

| Rule | Detail |
|---|---|
| When | Every story is `done`. A draft publish moves nothing |
| Which epic | One in `docs/designs/`. An epic in another folder stays there |
| Links to the epic | Corrected in `docs/designs/README.md`, the plans folder and `docs/backlog/` (`.md` files): a path from the repository root, or from the folder of the file. A URL stays |
| Links in the epic | A relative link to a file or folder that exists gets its new path |
| `flow.json` | The new path in `design`, `epic` and `accepted_design`. So a later `design start` takes only the new path |
| An edit with no commit | In the epic, or in a file that names it, or a file at the new path: an `error` that lists the files. Commit or restore them, then publish again |
| After a stop | Run `design publish` again. With no commit yet, it takes the recorded changes of the stopped move back and moves again. After the commit, it only records the path |

## The Done State

A flow whose work ended is `done` (`flowdone.py`). It needs no watcher. The field
`result` of `flow.json` says how it ended, and `flow status` shows it:

| `result` | Meaning | Final request of an epic |
|---|---|---|
| `complete` | No problem of the flow is open | A normal request that can merge |
| `incomplete` | At least one problem is open, such as a blocked story or failed final checks | A draft with the list of the problems. No request when no story is merged, or when the request cannot open |

**Note:** both rows are the state `done`. A flow that the user stopped is `stopped`,
and it has no result. A missing approval and an option that a timer took are no problem.

```
   epic gate · publish · part with no result · end pass
   · design publish · flow done
 active ───────────────────────────────────────▶ done
   ▲                                               │
   └─ requeue · flow conduct · resume · new run ───┘
      · new question  (`reopened` in flow.json)
```
**Note:** the publish ends a SIMPLE flow. For an epic of the conductor, the end comes when the
final request can merge, or when nobody can go on with it. `design publish` ends only an epic
with no open conductor record. New work opens the flow again ("How an
ended flow opens again").

| What ends the flow | When |
|---|---|
| The epic gate of the conductor (`conductepic`) | Each story ended, the final pull request exists, and it can merge into the base: no conflict, and the result of its checks permits the merge, also in the last look ("The epic step"). `flow next` ends with `FLOW done`, and with `◆ ready to merge` when no problem is open |
| The end of a part with no result (`conductgiveup`, `flowend`) | A question of the design stage, the SIMPLE story or the epic step has no answer ("The end of a part with no reply"). The flow is `incomplete` |
| An epic with no merged story (`conductepic`) | At once, with no request. The flow is `incomplete` |
| The end pass (`endpass`) | The watchdog gave up the conductor, and nobody started it again ("The end pass"). The flow is `incomplete` |
| `design publish` by hand, only in a flow with no conductor record or with one that ended | Every story is `done`, and the final pull request has its proof. With a record that did not end, the command publishes only (below) |
| `publish` of a SIMPLE flow | The status of the run is `done`, and the publish ended. This counts for mode `pr`, `push` and `off`, for a repository with no remote or no request tool, and for a run with no new commit. A publish with a request needs the proof of that request |
| `flow done` | At once |

A flow with a `conductor.json` that did not end stays open at `design publish` by hand (`flowdone.close_epic`),
also while a question of the epic step is open. A lost `conductor.json` comes back from the
mirror first. The command sets `reopened` before it saves the request (`flowdone.keep_open`). So a
flow with a proved request is not finished, and the watchdog starts a lost conductor again, also
after a kill of the command. Then the gate ends the flow. A question can open a flow whose record
is `done`. No conductor runs for it again, so the command ends that flow.

A recorded final request also ends an open question `epic-no-pr`, as after a publish by hand: the gate
cancels it and goes on with the request, also with a request that has no proof yet. The
publish gets new tries. So the timer of this question cannot finish the flow with no last
look. While a publish by hand runs, the timer answer waits: this close holds the lock of the
final request. An answer of the user to this question still counts. The conductor asks this
question only when `flow.json` records no final request. So each recorded one ends it, whatever
its time: also one of a question that an older driver asked. A publish can also end before the
flow records its request: a kill, an interrupt, an error after its create or a create with no
answer. Its journal stays, and it ends this question too when it started, or started its create,
after the last publish of the conductor with no request began. The gate looks the request up. An
older journal does not count: the conductor looked for its request after it. A journal that
cannot be read, or has no valid time, also ends this question. The next publish says why, or
it looks the request up and ends the journal.

The chat shows the final report one time for each end, `complete` or `incomplete`: on the
`REPORT` line, or on the wake line of the watchdog ("The Report Line"). The driver makes
the text. A `FLOW done` with no `REPORT` line gets no new report. At
`complete`, the request of an epic is ready to merge, and the owner merges it. At
`incomplete`, the draft lists the open problems, and the report names them.

After `done`, the final request belongs to the owner. The owner also handles a conflict, a
failed check or a push on `epic/<slug>` that comes later, before or after the report. The
driver opens no flow and starts no model for it, and only the clean-up looks for the merge
("The Later Merge"). The chat corrects nothing ("End the Flow" in `orchestrator.md`).

A `failed` or `stopped` run does not end its flow by itself, also with a draft pull
request. A failed push, a pull request that was not created and a publish that
stops with an error do not end it either. The conductor asks its question first,
and only the end of that part ends the flow. A flow with a
live session, and a paused or stopped flow (also `pausing` or `stopping`), does not become `done`.

| Part | What a `done` flow changes |
|---|---|
| `flow next` | Prints the last news, the `REPORT` line of this end (one time: "The Report Line") and `FLOW done`, and ends at once |
| Hooks | Ask for no watcher, and report no missing watcher |
| Supervisor | Sends no wake line, and does not linger |
| Watchdog, wake-up, account switch | Restart and move nothing. The only wake line is the report line of the watchdog, when no chat watches ("The Report Line"). The watchdog finishes a reopening with the mark `reopening`, and it runs `flow cleanup` for a due record `cleanup` ("The Later Merge") |
| `flow recover` | Gives no item, except for a flow that is due |

A launch opens a `done` or finished flow again, before its supervisor starts.
The flow is `active`, and `flow.json` gets `reopened` (the time). An old `publish`
or `epic.pr` record then does not make it finished, so the new run has a
watcher, a restart and a wake-up.

The end also counts up `ends` in `flow.json`, and each question keeps the count
that it saw (`flow_ends`). An open question with a lower count is cancelled on
the next queue call, also after the flow opens again: nobody acts on its answer.

The end writes the field `result` in the same write as `done`. First, the end solves each problem of a `done` story. The publish of
the done run of a SIMPLE flow solves the problems of its story too, except the class `change`. A new
question and a requeue remove the field. Before the end of a flow, its request gets the same
problems ("The list of problems in the request").
An answer that a kill stopped does not change that: its journal only closes.

### The Report Line

A chat gets one line about the final report for each end of a flow. The line names the
command `report` with `--text` or `--group`, and then `mark-reported`. With `--group`, the
mark has `--group` too, so one mark is for each flow of the report.

```
the end state is written ──► due ─┬─ a chat watches ─► flow next prints the line ───────► given
 (`done` or `stopped`)            │
                                  └─ no chat ─► pending ─► one wake line ─┬─ it is out ─► given
                                                   ▲                      └─ nobody ────► failed
                                                   └────── 30 min, 3 more times ────────────┘
```
**Note:** `flow next` gives the line to a chat that watches. The watchdog sends it when no chat
watches (`reportline.watch_pass`). Both use one record, so the chat gets the line one time.

`due` is in the same write as the end state, so a kill loses no line. In `flow next`, `given`
comes after the print. A kill between these two gives the line one more time.

The record is the field `report_line` of `flow.json` (`flowdone.owe_line`, `reportline.settle`):

| Field | Value |
|---|---|
| `key` | The end that the line is for: the state and its saved time, such as `done:1797415250.75` (`flowdone.end_key`) |
| `state` | `due`; `pending` (a wake line goes out now); `failed` (the wake line reached nobody); `given` |
| `path` | What wrote the state: `next` is `flow next`, `wake` is the watchdog |
| `t` | The time of the state |
| `tries` | The number of wake lines that the watchdog tried |

| Rule | Effect |
|---|---|
| The line is due | The flow is `done` or `stopped`, it has no field `reported`, and no record with this `key` is `given` (`reportline.due`). So an end of an older version is due too, and a new chat gets no second line |
| A paused flow | It did not end: no line |
| A flow that opens again | The write that opens it removes `reported`. The next end has another `key`, so it gets its own line. `flow stop` removes `reported` too, because that report was of the time before the stop |
| A new end | `flowdone.owe_line` removes `reported`: a mark of work before this end holds no line back |
| `--group` or `--text` | `--group` when more flows ran in the same time and none of the other ones runs now. Else `--text`, also when the records of another flow cannot be read (`reportline.commands`) |
| The mark of a group | The report saves the flows that it showed in full, each with its `key`, in `group-report.json` in the folder of the named flow (`flowdone.save_shown`). The mark reads this file (`flowdone.mark_group`). A flow with no end (it runs, or it is paused) is not in the file, so it gets no mark, and its end gives its own line. The next group report of the named flow replaces the file. The state mirror has no copy of it: after a loss, print the report again |
| One line only | The one that gives the line tests `due` again under `watcher.lock`, and it writes the result under the same lock. The lock order is `watcher.lock`, then `flow.lock` |
| A terminal watcher | It takes no line: it prints the report itself and marks the flow as reported. No wake line goes out while it watches |
| `flow stop --after-task` with no chat | The conductor exits, so no process ends the stop. The pass of the watchdog runs `flow status` for a `stopping` flow with no live runner and a stop of the last 24 hours (`reportline.end_stop`). The flow becomes `stopped` and gets its line. The pass restarts and moves nothing |

**The wake line.** `autopilot: report flow <flow> (it ended and no chat watches it): run <the
report command>, show its text as it is, then run <the mark command>`. It goes to
the targets of "The Wake Targets". The notification names the same two commands, with
`autopilot` in place of `AP`.

| Rule of the wake line | Effect |
|---|---|
| When | The line is due, no chat and no terminal watches, the last watch ended more than 3 minutes ago, the network is on ("The Idle Wake-up") and `AUTOPILOT_WAKE` is not `off` |
| `pending` | The watchdog writes it before the line goes out. After a kill there, nobody knows if the chat has the line. So no second wake line goes out, and the next `flow next` gives the line |
| `given` | Only after a confirmed delivery. Then `flow next` gives no line |
| `failed` | The watchdog tries again after 30 minutes, 3 more times at most. `flow next` still gives the line at each time |
| Age | An end with a record has no limit: a watchdog that was off sends the line later. An end with no record (an older version) gets one in its first 24 hours only, so an upgrade sends none for an old flow |
| A held lock | The watchdog waits 2 seconds for `watcher.lock` and for `flow.lock`, and it does not wait for `git.lock`. Then its next check tries |
| A clean-up | A clean-up takes `git.lock` before `flow.lock`. So each path of the line holds `git.lock`, and a long push of the clean-up cannot block the write of the result. `flow next` waits up to 6 minutes for it, and takes it before `watcher.lock`. The watchdog takes it after `watcher.lock` with no wait, from `pending` to the result |
| A damaged flow | An `error` for this flow in the log of the watchdog. The other flows go on |
| The end of the watchdog | A line that can still go out is work. A line that is `pending` or `given`, or that was tried 4 times, is none |

In a check result, the key of this pass is `report <flow>`.

### How an ended flow opens again

One function opens an ended flow (`flowreopen.reopen`). A requeue,
`AP flow conduct`, `AP resume` and a new run use it. A new question uses
`flowdone.reopen`, which changes only `flow.json`. Each of them removes the record `cleanup` and the
field `reported` in the write that opens the flow, and so does `flow resume`. So no later look removes work of an open flow.

```
flowreopen.blocker gives a reason ──► no write: the flow stays closed
       │ None
       ▼
flow lock ─► conductor record lock ─► the stopped state, `final_merge` and the dependencies again
  1  flow.json       `reopening` holds the story ID; the story goes to `queued`;
                     `reopening_run` holds a new run of a SIMPLE flow
  2  retry.json      the entries of the marked stories and of `epic` go
  3  conductor.json  new allowances, no refusal, no question of the end; `running`;
                     a new run of a SIMPLE flow adds its stage `run` to `trail`
  4  flow.json       `active`, `reopened`; no mark, `reported`, `result` or `cleanup` (last write)
```
**Note:** the last write opens the flow. The mark `reopening` stays until then.
After a kill, the same call does all writes again.

A flow is due (`flowreopen.due`) when it is not stopped, and its record is not
`stopped`, and one of these is true: the mark `reopening` is there, or a story is
`queued` and the record or the flow is `done`. A flow with no record is never
due, and it gets no record.

| Caller | Rule |
|---|---|
| A requeue (`design step --state queued`) | It opens the flow, then starts a conductor (`--by requeue`) when none goes on with it ("The requeue") |
| `AP flow conduct` | It opens a flow that is due. A refusal gives `conductor: idle` and keeps the open question of the epic step. A refusal for a merged final request also sets the record to `done` and removes the mark, with one note |
| `flow recover` | A flow that is due gives one `continue` item, `AP flow conduct --flow ID`, and no story or worker item |
| The watchdog | It starts the conductor for a flow with the mark |
| A resume or a new run (`sessionlaunch.launch_supervisor`) | In an ended flow (finished, or a `done` record), it asks `blocker` before the launch lock. A refusal starts no runner, removes the session folder and gives the reason |
| A new run of a SIMPLE flow | The record gets the stage `run` and the new `run_session` for the SIMPLE story, with no `published` and no `ask`. So the conductor watches and publishes the run. `flow.json` keeps the run in `reopening_run` until the last write, so `AP flow conduct` has it after a kill |
| A run of a SIMPLE flow that a kill left with no supervisor | The record names the run before its supervisor starts. So the conductor finishes this start one time (`conductheal.launched`), also for the first run of the record. A start that fails asks `run-start`. Before that, the conductor reads the final request. A merged request: no run starts, and the flow and the record become `done`. A request that cannot be read: the question `run-start` |
| A plan or a plan review in a SIMPLE flow | The record stays `done`. Else the conductor closes the flow again when the session is lost |
| A resume or a new run of a complex flow | It queues no story. The record leaves `done` only when a story is `queued` |

Two rules of the conductor ("The End Stages") keep a flow with an `epic.pr`
record open too:

- It sets `reopened` before it asks a question of the epic step. Else the
  question wakes no chat, and the watchdog starts no lost conductor.
- A story with a merge conflict is work left while the record of the conductor is
  not `done` or `stopped` (`conflict_open`). Else an early draft pull request of
  the epic would end the fix cycle of the conflict.

## Clean-up of Merged Work

`design merge` (a story), `side clean` (a side task) and `flow cleanup` (a whole flow, "The Clean-up of
a Whole Flow") remove what a merge made useless. One class does each removal (`removal.Removal`).

```
read the host ──▶ places.lock ──▶ last look ──▶ save the proofs ──▶ worktree ──▶ remote ──▶ local
 the two tips      (one for all    folder, users,  in the creation    no --force   branch     branch
 and their proof    flows)         tips, owner     record                         (lease)   (update-ref)
      │                                 │
      └── no proof, or a reason to keep ┴──▶ nothing is removed (`recovery` decision, reason code)
```
**Note:** each check comes before the first removal. Each result is saved at once, so the same
command finishes the job after a kill.

**The merge proof** (`mergeproof.py`) holds for one exact commit. The local tip and the remote tip
each need one of these proofs:

| Proof | When |
|---|---|
| `ancestor` | a target has the tip in its history |
| `request` | the head of the merged request has the tip in its history (a squash or a rebase) |
| `patch` | a target, or the head of the merged request, has the patch of each commit (`git cherry`: a cherry-pick) |

- A target is a branch as the remote has it now. A local base or the `HEAD` of a checkout can be old,
  so they prove nothing. Only a repository with no remote uses its local branch.
- The request counts only as a whole (`prhost.merged_request`). It is merged into the recorded base,
  it has the recorded URL, it is in the repository of the recorded remote, and it comes from no fork.
- The proofs come with no lock. So under `places.lock`, the driver reads the target branch of each
  proof again. A target that lost the proved commit keeps the work with the code `unmerged`.
- A removal that stopped partway leaves its proof in the record. The next try uses it only for the same
  tip in the same repository (`place`), and only while the target has the proved commit or is gone. A
  target that nobody can read keeps the work with the code `unread`.
- `git cherry` leaves out merge commits, and a merge commit can hold the resolution of a conflict. So
  each merge commit outside the target needs its own proof. Git merges its two parents again with no
  conflict and gets the same tree. An octopus merge and a Git older than 2.38 give no proof.

| Work | Targets |
|---|---|
| a story | the epic branch. After the merge of the final request, also the base and the request |
| the epic | the base of the final request, and the request |
| the run of a SIMPLE flow | the base of its request, and the request. An older run: also the branch of the current run |
| a side task in the repository of the flow | the epic branch, the run branch and the base. After the merge of the final request, also the request |
| a side task in another repository | the branch that the task started from (`work.target`) |

**The reasons to keep a part.** With one of them, the worktree and both branches stay, except where
the table says something else.

| Code | Reason |
|---|---|
| `no-record` | the flow has no creation record of the branch: a flow of an older version, or a branch that the runner made in the main checkout |
| `reused` | the flow did not make this part. A remote or a local branch with this code stays alone: the other parts can go |
| `other-owner` | the branch has no owner mark of the flow |
| `unmerged`, `no-target` | a tip has no proof, or no record says where the work goes |
| `unread` | nobody can read a fact now: the host, a record, the changes or a session |
| `moved` | a tip moved after its check |
| `elsewhere`, `other-branch` | another folder has the branch, or the recorded folder does not have it |
| `checkout` | the folder is the checkout of the flow or the main checkout |
| `changes` | the worktree has changes or untracked files, also an untracked or ignored config that differs from the one of the checkout. The driver looks again right before it removes the folder |
| `push-urls` | the remote has more than one push URL. A delete goes to each one, and the driver reads the first one only, so both branches stay |
| `repointed` | the flow made the branch in a repository that the push URL of the remote does not name now. All three parts stay, also when the branch is not there: the driver read another repository. With several such repositories in the record, a try deletes the branch at the named one and keeps the other ones for a next try |
| `interrupted` | a delete of the remote branch began, nobody saw its end, and the branch is there. Somebody can have made it again, so the remote branch stays. No later try deletes it. The local branch goes |
| `session`, `inside` | a session works in the worktree, or the command itself runs there |
| `used` | another record uses the folder ("The Users of a Folder") |
| `busy`, `failed` | the lock of the places was not free, or Git refused the removal |

A flow that another flow took over, or an epic with the owner mark of another flow, is an error of the
command ("Take Over an Epic").

A folder with no file and the entry of a missing folder hold nothing. They go first, also when the
branch has no proof. A folder with empty folders only has no file, such as a leftover `.remember/logs/`.
The driver removes it with `rmdir` only, and a link counts as a file. `git worktree remove` drops the
one entry of a missing folder. The driver never runs
`git worktree prune`, because it drops the entries of other flows too.

The local branch goes with `git update-ref -d <ref> <tip>`: Git fails the delete when the tip moved.
`git branch -d` is no option, because it compares only with `HEAD` or the upstream. `update-ref`
leaves the settings of the branch, so the driver removes the section `branch.<branch>` after it.

An untracked config copy (`.ralphex/config`, `.agrouter/config`,
`.autopilot/config`, `.ralphex/scripts/`) that is equal to the file of the
source checkout does not count: the driver deletes the copy first. An
untracked runner log (`.ralphex/progress/`) does not count too. Before the
removal, the driver copies a router log that is inside the worktree to each of
its sessions (`router-kept.log`), so the report keeps the models.

The result (`cleanup`) holds `removed`, `done`, `worktree`, `branch`, `remote_branch` and
`local_branch` (`deleted`, `gone` or `kept`) and `kept` (the reasons). A story
records `worktree_removed: true`. A refusal is never an error of the command:
fix the cause and run the same command again.

### The Clean-up of a Whole Flow

`flowclean.clean` cleans one flow. It is safe to run again, also after a kill.

```
read the final request ─► end finished sessions ─► read and prove each tip      (no lock)
      │
      ▼  for each piece of work: side tasks, stories, older runs, then the epic or the run
git_lock ─► places.lock ─► flow.lock ─► is the flow still the same? ── no ──► stop
                                              │ yes
                                              ▼
                      last look ─► worktree ─► remote branch ─► local branch
      │
      ▼
save the marks and why the rest stays
```
**Note:** the host reads and the waits come first, with no lock. Under the locks, the driver checks the
flow again and then removes. A requeue or a new question waits for `flow.lock` until the removal ends.

| Final request | What goes, with a merge proof | What stays |
|---|---|---|
| none, or open | `done` stories, `done` side tasks, older runs | the epic (SIMPLE: the current run, and each branch with a request) and each story that is not `done`: a requeue needs it |
| merged | the epic or the run too, and all other merged work | work that is not merged, and side tasks that are not `done`. The epic of a flow that is not `done`: its stories can still need it. The run of a SIMPLE flow that is not `done`, when a newer run started after the published one |
| closed, or nobody can read it | nothing | all |

**When the driver starts it.** The driver runs the same clean-up itself (`flowclean.tidy`). So the final
request opens with only its own branch and worktree left.

```
stories merged ─► clean-up ─► the final request ─► the last text of the request ─► clean-up ─► `done`
                     │                                                                │
                     └────────── a failure is one line of the flow log ───────────────┘
```
**Note:** the clean-up comes two times, before the request and before the end. No result of it stops the
request, makes it a draft or holds the end.

| Time | Where |
|---|---|
| Before the final request | The epic gate (`conductepic`), the request from the pushed commits (`epicdirty.pushed_request`), `publish` of a run with no story, and `design publish` by hand |
| At an end | `flowend.settle`, after the last write on the host: the conductor and the end pass. The end of the design stage, which has no request (`flowend.last_clean`) |
| After an end by hand | `publish`, `design publish` and `flow done` |
| The last end pass | `flow cleanup --no-host` as a subprocess, with no call of the host |

- A stop answer of the user, `flow stop` and `flow pause` start no clean-up. Each worktree stays then.
- The caller holds no lock: the clean-up takes its locks itself.
- A publish by hand (`publish`, `design publish`) keeps the branch and the worktree that it publishes,
  also when an older request of them is merged.
- The conductor first leaves a folder that can go (`leave_folder`): it changes to the checkout of the
  flow. A person who runs a command in such a folder keeps the folder.
- With no call of the host, only work in a repository with no remote can go. All other work stays with
  the code `no-host`, and a later `flow cleanup` removes it.

The clean-up takes each creation record of the flow. A branch that `flow.json` or `side.json` names
with no creation record stays, and `flow.json` gets it in the list `unrecorded` (`kind`, `id`,
`branch`, `folder`, `code`; after a try also `left`, the parts that stay, and `remote`). So the report
can name it.

**The deliverable.** A SIMPLE flow with the publish choice `push` or `off` has no request. Its current
run is the result of the flow, so it stays with the code `deliverable`. This is no failure.

**The refusals.** A held flow ("Pause and Resume a Flow"), a flow with the mark `reopening` and a
flow that another flow took over lose nothing. A flow whose state, `ends` count or final request changed since the start loses nothing
more. `flowclean.clean` gives this as `refused` and raises no error. `flow cleanup` makes an `error` of
it when there is no result of any work, else it prints `refused` beside the results.

**The saved merge.** Before the first removal after the merge, the driver saves `final_merge` in
`flow.json` (`url`, `head`, `t`). A requeue can read the host before the merge and then wait for
`flow.lock`. `flowreopen.reopen` finds `final_merge` and refuses it, because the epic is gone.

The key `keep` of `cleanup` in the creation record says why no try came:

| Code | Reason |
|---|---|
| `request` | the branch or worktree of the final request, before its merge |
| `open` | a story or a side task that is not `done` |
| `deliverable` | the result of a flow with `push` or `off` |
| `closed` | the final request is closed with no merge |
| `unread` | nobody can read the final request now |
| `no-host` | the removal needs a read of the host, and the last end pass makes none |
| `busy` | another command held a lock, so the try did not start |

The next try removes the key. The records of the work get their marks as before: `worktree_removed`,
and `cleaned` when nothing is left. They are in the story, the side task, `epic` or `run`.

**The conflict of the epic.** The report asks the epic branch if the last conflict of the epic is
resolved. So the driver saves the answer before it removes the branch: `epic.conflict` of `flow.json`
(`commit`, `resolved`). A removed branch alone resolves no conflict.

### The Clean-up in the Report

`cleanfacts.py` makes this part of the report from the saved records. It reads no host and no Git.

```
creation records, `unrecorded`, states of the stories and side tasks
      │
      ├─► `cleanup`: one row for each branch ── removed, kept, or the deliverable
      │
      └─► does it stay in a `done` or stopped flow, and is it not the expected final work?
              ── yes ─► `problems` ─► `owner_actions`
```
**Note:** the problem is a row of the report only. It is no problem record of the flow, so it changes no
`result` and no draft state. A later removal ends the row.

| Work that stays | Problem |
|---|---|
| in an active, `pausing` or `paused` flow | no |
| the expected final work: the branch of the recorded final request with the code `request`, before its merge | no |
| the same, after the merge (`final_merge`) | yes |
| the branch of a final request that the flow never opened | yes |
| a story that is not `done`: it waits for a requeue | yes |
| the branch of an older or a later run with no request of its own | yes |
| the deliverable (`push` or `off`) | yes |
| all other work, also a side task that is not `done` | yes |

Each reason code has one fixed text and one step with its command. When a new clean-up can remove the
work, the step ends with `AP flow cleanup`. When the driver can never prove its right to remove it, such
as with no creation record, the step gives the Git commands. A row of side work has its id and fixed
text only.

| Work that stays | Step of the owner |
|---|---|
| a story that waits | `AP design step <id> --flow <flow> --state queued`, first for each failed or blocked story that it needs. A `running` or `merging` story gets `--state failed` before it. The Git commands remove work that nobody wants. No requeue after the merge of the final request |
| a final branch with no request | `AP design publish --flow <flow>` (an epic) or `AP publish <session>` (the newest started run of a SIMPLE flow, when it works on this branch) |
| a run branch that the request of the flow does not cover | look at its commits, then remove it with Git |
| a result branch | look at its commits, then remove it with Git |
| work of a `stopping` or `stopped` flow | `AP flow resume --flow <flow>`, as for each open problem |

The text report (`reportwork.py`) has one row in its clean-up table for each branch: why the flow made
it, its removed parts, is it merged, and its state. A kept branch with a row in "Problems" points to that
row in place of its reason. An unknown merge status shows as `not known`. Below the actions of the user,
it prints one "what is left" line (`**Left:** ...`) only when all of this is true: `result` is `complete`,
there is a final request with no merge, no problem has the class `cleanup`, and the only `cleanup` row
that is not `removed` is `epic` or `simple`, with the branch of the request and `worktree` in `left`.

### The Later Merge

The owner merges the final request after the end of the flow, often with no chat. The watchdog finds
this merge, and then the clean-up removes the rest (`cleanwatch.py`).

```
the flow is `done` ─► the record `cleanup` in flow.json ─► each check of the watchdog
                                ▲                                │ is the record due?
                                │                                ▼
                                │          the next read is saved ─► the child `flow cleanup`
                                └── a later try can remove something ◄───┘
                                                 │ no
                                                 ▼
                                          the record goes
```
**Note:** the record is in the same write as the state `done`. The watchdog saves the time of the next
read before it starts the child. So a child that fails does not run in each check.

| Field | Content |
|---|---|
| `request`, `base`, `remote` | the final request, its base and its remote. `request` is `null` for a flow with no request |
| `t` | the end of the flow. The times count from it |
| `next` | the time of the next read |
| `sessions` | the live sessions that hold merged work. When one of them ends, the record is due at once |

| Case | Rule |
|---|---|
| The end of a flow | The record comes when the flow has a final request, or something in `made` that is not removed |
| The time of the reads | Each `final_check_retry_delay` (1 h) for `final_check_wait` (14 days), then once a day |
| The end of the record | Nothing is left that a later try can remove. These do not hold it: work with no creation record, a `reused` part, a branch with another owner, the deliverable, and work that only a requeue or a publish can continue |
| A closed request | It removes nothing. The driver reads it until `final_check_wait` is over. Later, `flow cleanup` by hand still works |
| `flow cleanup` by hand | It does the same work and updates the record. It writes a missing one, so an older `done` flow gets one too |
| A requeue, a new run, a new question or `flow resume` | The write that opens the flow removes the record. A child that runs then finds another state under the locks and removes nothing |
| A flow that another flow took over | The next look removes the record |

The record is work for the watchdog: it stays alive, and a new watchdog reads the record again. The
pass opens no flow, and it resumes no session. The child has the environment of the watchdog. When the
login of `gh` or `glab` is only in a variable of the chat, the child cannot read the request. The work
then stays with the code `unread`, and `flow cleanup` by hand removes it.

### The Users of a Folder

Before the removal, `placeuse.py` reads the records of all flows, all side tasks and all sessions of
the state root. A folder that one of them uses stays.

| Record | Counts |
|---|---|
| the epic, story and run worktrees and the creation records of each flow, in each state | yes. Not when the record says that the worktree is removed, and not for a `done` flow with another branch: the name of a sibling folder comes again |
| the checkout of a flow in the folder | yes |
| a flow that another flow took over | not for a folder and branch of its list `moved`. Its other folders, side tasks and sessions count |
| a side task with `--dir` in the folder | yes, in each state. Not a `done` task of the same flow: a follow-up works in the worktree of the first task. While a task is not `done`, a `--dir` folder around the worktree counts too |
| a side task with `--repo` or a worktree in the folder | until it is cleaned |
| a session of each flow, or of no flow | while a process of it lives or can still start |
| a record that nobody can read | yes (`unread`) |

A decision model can have its result while its session still waits. So the driver ends an own session
in the worktree (`placeuse.end_finished`), but only when all of this is true: the result is saved,
`agent_exit_wait` passed after it, no newer session resumed it, and no runner of it lives. It does
this before it takes `git_lock`, because a resume can hold its own lock and wait for `git_lock`.
Until then, the worktree stays with the code `session`.

### The Creation Records

A flow records each branch and each worktree that it makes (`creation.py`). The list `made`
of `flow.json` has one entry for each repository and branch.

```
intent in flow.json ──▶ owner mark ──▶ git worktree add ──▶ fact in flow.json
intent in flow.json ──▶ git push --porcelain ─────────────▶ fact in flow.json
```
**Note:** the intent comes before Git. So after a kill, the rerun knows that the flow wanted
this folder, or this commit on the remote, and it does not record its own work as a reuse.

| Field | Content |
|---|---|
| `kind`, `id` | `epic` (`epic`), `story` (the story ID), `run` (`simple`) or `side` (the task ID) |
| `repo`, `git_dir` | the checkout that Git ran in, and the common Git folder. `git_dir` and `branch` are the key, so a side task in another repository has its own entry |
| `branch`, `branch_state` | the branch, and `made` or `reused` |
| `folder`, `worktree_state` | the folder of the worktree, and `made` or `reused` |
| `intent` | `true` from the intent to the fact |
| `remote` | `name` and `state` (`made` or `reused`). It is there after the first push of the flow. A `made` one names each repository that can have the branch, in one of three fields, until the clean-up looked there. `urls`: a push made the branch there, as the output of Git says. `open`: the commit of each push that nobody saw end, by its repository. It joins `urls` only when that repository has this commit, and a look at another repository keeps it. `deleting`: the clean-up began a delete there, and nobody saw its end. The names have no login. A local path is a full path. SSH and HTTPS give the same text for github.com and gitlab.com only: another server keeps its exact path, and another SSH server also its user and port. After a kill, only the first push URL is known. After the clean-up saw that the branch is gone from each repository, `state` is `reused` |
| `cleanup` | the clean-up, after its first try: `proof` and `remote_proof` (`by`, `target`, `commit`, and `place`: the repository of the target), the checked `local_tip` and `remote_tip`, and the result of `worktree`, `remote_branch` and `local_branch`: `removed`, `gone` (it was not there), a reason code ("Clean-up of Merged Work"), or `null` while the removal runs. `keep` says why no try came ("The Clean-up of a Whole Flow"). `sessions` has the live sessions that hold the worktree of merged work |

| Case | Record |
|---|---|
| Git makes the branch and the worktree | both `made` |
| the branch was there, Git makes the worktree | branch `reused`, worktree `made` |
| the worktree was there | both `reused`. The branch keeps `made` only when an earlier fact says it and the worktree is in another folder now |
| a rerun after a kill finds the worktree in the folder of the open intent | the states of the intent: `made` stays `made` |
| a worktree is made again (`flow resume`, or a restart of the supervisor) | worktree `made`; the state of the branch does not change. With no earlier entry, the branch is `reused` |
| `git worktree add` fails and leaves no branch and no folder | the entry of before |
| the push made the remote branch: `git push --porcelain` shows `*` | remote `made` |
| the remote branch was there, also with an equal tip | remote `reused`, or the state of an earlier fact |
| the rerun after a kill or a failed push finds the remote branch | `made` only when its tip is the `sha` of the open intent, else `reused` |
| a push of a branch with no entry | no entry: nobody knows who made the branch |
| a worktree is made again after a clean-up | no `cleanup`, and no `remote` when the clean-up removed the remote branch |

**Note:** `reused` and a missing entry both mean that the ownership is not certain. A flow of
an older version has no entry. A branch that the runner made in the main checkout has none too.

A new branch of the epic, of a story, of a run and of a side task gets the owner mark
`branch.<branch>.autopilotflow` before Git makes it. A run can also use a branch of another
flow. Its entry then says `reused`, and `flow resume` makes the worktree of this run again,
although the mark names the other flow (`creation.on_borrowed_branch`).

`flow rebuild` makes the epic worktree before `flow.json` is there. Its entries go into
`made-intent.json` of the new flow folder first. The new `flow.json` takes them, and then the
driver deletes the file. After a kill, the next `flow rebuild` reads the file first. When the
file is lost, the epic worktree is there with no entry, so its record says `reused`.

## The Wake Targets

The supervisor, the watchdog and the nudge of a question send a wake line to
the owner chat. One helper (`wake.deliver`) tries the targets in this order:

```
tab of the chat ──fails or none──► orca agent send <agent id> ──fails or none──► notification
```
**Note:** the line goes to the first target that takes it. A missing or failed
command goes to the next one.

`wake.deliver_checked` does the same and also says if the delivery is confirmed: a
target took the line, or the notification tool gave `sent`. The report line needs
this ("The Report Line").

| Record | Holds | Written by |
|---|---|---|
| `tab` | the terminal pane that can be typed into | `flow start`, `flow next`, `next`, `wait` |
| `agent` | the Orca chat id (`ORCA_AGENT_SESSION_ID`) and the full path of `orca` | `flow start`, `flow next` (`flow.json` only) |

`flow wake --fire` writes both records of a flow too. A terminal watcher (`flow
start --watch`, `flow watch`) writes none of them ("The Terminal Flow").

The record keeps the path of `orca`, because the supervisor and the watchdog
have no `ORCA_*` variable. A new chat replaces both records, also with
nothing, so no line goes to the pane of an earlier chat. A call of the same
chat with no target keeps them. The line holds fixed text and ids only.

### The Wake Record

`flows/<flow>/wake.json` records when the chat of a limited flow must wake
(`wakeplan.py`).

| Key | Holds |
|---|---|
| `at` | The wake time in epoch seconds: the limit reset plus 2 minutes |
| `reset` | The reset time of the limit that the wake-up is for |
| `reason`, `by`, `armed` | Why, who (`chat` or `watchdog`) and when it was armed |
| `account` | The account of the chat at that time, with no token |
| `cli`, `session` | The tool and the session of the limit episode; null with no episode |
| `sends` | The times at which the wake line was sent |
| `taken`, `fired` | When a chat took it, and when a fire ran; null while it waits |
| `handled` | The reset times that are settled; a new wake time keeps them |

The record is pending while it has a time, no chat took it and no fire ran.
Of the open limit episodes of the flow, the last reset up to `at` gives
`reset`, `cli` and `session`. With no such reset, `reset` is `at` minus the
margin, and the newest episode gives `cli` and `session`. A chat takes a due
wake-up only with a watch that started after `at` (`wakeplan.take`), so an old
watch of a limited chat takes nothing. The first fire takes it too
(`wakeplan.fire`).

**The chat.** `flow next` and `flow wake` give the chat its part of the
wake-up.

```
flow next: LIMIT ─► flow wake --at ─► host wake tool ─► flow next: WAKE ─► flow wake --fire
                                                                             │
                                          limited ─► new `at` (set the tool again)
                                          free    ─► record fired ─► flow recover plan
```
**Note:** the watchdog below is the fallback when the chat or its wake tool does
not act.

`flow next` asks for a wake-up (`wakeplan.to_arm`) while the chat armed none.
It takes the first reset to come: of the open limit episodes with a reset time,
and of a pending record that the watchdog armed. A settled reset, a limit that
the session leaves for another account and a stopped flow give no line. While
the chat has a wake-up that waits, only a limit that is over before it gives a
line. The later limit stays open, so it comes again after the fire.

Only a flow has a wake record: a run with no flow gets no wake-up.

Two limits of a flow get no wake-up either. A limit with no `resets_at` (only text such as
`resets 3pm`) and no disk record of the CLI gives no time. A limit of the chat
alone, with no limit episode of a runner, leaves nothing to arm from. The chat
or the user then continues after the reset.

**The wake pass.** The watchdog does it last in each check
(`wakeplan.watch_pass`). It is the fallback for a chat that has no host wake
tool. It makes no model call.

```
open limit episodes ─► arm (the chat armed none) ─► wait ─► `at` ─► line ─► 30 min ─► line (3 more)
                                                  │
                  flow stopped or finished, or another account of the chat ─► cancel
```
**Note:** a chat that takes or fires the record ends the lines at once. A cancel
sets `at` to null.

| Rule | Detail |
|---|---|
| Open episode | Of the newest session of each step. The session is not `done` or `stopped`. A `failed` one counts only for a long limit that it handed over |
| Reset time | `resets_at` of the episode, else the disk record of the CLI (`quotadisk.disk_step`) |
| Skipped | A limit that the session leaves for another account of the chat, and a reset that passed more than 24 h ago |
| Choice | The last passed reset, which covers the earlier ones, else the first one to come |
| Replaced | A record of the watchdog that still waits for its time, by a limit that is over before it. A record of the chat stays |
| Line | `wake.deliver` ("The Wake Targets"): `autopilot: wake flow <flow> (...): run flow wake --flow <flow> --fire, then flow next --flow <flow>` |
| `handled` | The reset of a record that is taken, fired, cancelled or sent the last time. A fire adds each passed reset of the open episodes. The pass never arms a handled reset again |

**The supervisor.** A pending wake-up holds its wake line back
(`left_to_wake_up`):

| Time | The supervisor sends a line for |
|---|---|
| Before `at` | A waiting question, or a run that is `done`, `failed`, `stopped` or `stalled` |
| From `at` until a chat takes the record | A waiting question only. The watchdog sends the wake line |
| After the last wake line, with no chat that took the record | A waiting question. Also one line for a run that became `done` or `failed` after that wake line |

### The Idle Wake-up

A chat can end while work is left: the network is off, its API fails or its
window closes. With no live session, nothing in the flow sees that. So the
watchdog wakes the chat (`idlewake.py`). It makes no model call, and the cause
does not matter.

```
flow with work left ─► watched, live, question or limit wake-up? ─ yes ─► count = 0
        ▲                            │ no
        │                            ▼
        │             count the awake time ─► 10 min ─► network on? ─ yes ─► line 1
        │                                                                      │
        └──────────────── a chat watches: start again ◄─ 3 more, 30 min apart ─┘
```
**Note:** each check of the watchdog follows this path for each flow. A chat that
watches the flow starts it again.

| Rule | Detail |
|---|---|
| Work left | The flow is `active` and not finished, and no final report covers it. The report (`mark-reported --flow`) covers it until a later claim or session start |
| No line | A stopped, `done` or finished flow ("The Report Line" has the line of an end), and a flow with no activity for 24 hours |
| Activity | The flow start, each claim and release, each session start, the last write of each supervisor, and the last `flow next` |
| Busy | A chat or a terminal watches the flow, a session of it runs, a question waits for the user, a limit wake-up still has a line to send, or the user stopped the newest session of a simple flow and nothing started after that. The 10 minutes start again |
| Awake time | The time between two checks counts. A gap of more than 5 minutes is a sleep of the machine: the 10 minutes start again |
| Network | The check of "The Lost Network" for the tool of the newest session. With no session, Claude or Codex must pass |
| Line | `wake.deliver`: `autopilot: reattach to flow <flow> (no chat watches it): run flow recover --flow <flow>, then flow next --flow <flow>` |
| Number | 4 lines at most, 30 minutes apart. A new watch starts the number again |
| Start | `flow start` and `flow next` start the watchdog. It stays until the last line of the flow |

`flows/<flow>/idle.json` holds `watch` (the last watch before the record: a new
one makes it void), `checked`, `awake` (seconds) and `sends` (the times of the
lines).

**One series of lines.** A lingering supervisor sends lines for an ended run
too. Both write the mark `flows/<flow>/woke.json`: `t`, and `session` or
`by: idle`.

| The mark says | Then |
|---|---|
| A supervisor sent the last line | The next idle line waits 5 minutes: the chat can still come |
| An idle line was the last one | No supervisor sends a line for an ended run, until a chat watches the flow. A waiting question, a run that started later and the one line after the last wake line still get their lines |

## Grouped Updates

`flow next` does not return for each step of a run (`grouped.py`). It holds
the routine updates back, so the chat wakes less often.

| Kind of event | `flow next` |
|---|---|
| Routine: `task-start`, `task-done`, `task-waiting`, `all-tasks-done`, `phase-start`, `commit`, `plan-review`, `review-skip-queued`, `review-skipped`, `router-warning`, `router-fallback`, `heartbeat`, `decision-start`, `decision-end` | Holds the line. `review-skip-queued`, `decision-start` and `decision-end` have no line |
| Important: every other event that is not quiet (such as `design-written` and `design-review-done`), also a `plan-review` with `warning` | Returns at once |

```
routine line ─► held ─┬─► an important finding ─► all held lines and the finding
                      ├─► 30 min ───────────────► all held lines
                      └─► timeout or a kill ────► still held
```
**Note:** the driver stores no line. The cursor of a session moves only after
its lines are printed, so the order stays and a kill loses none.

| Rule | Detail |
|---|---|
| Start of the 30 minutes | When `flow next` first sees a held line. The flow cursor keeps it (`held`), so the next call continues the same wait |
| Important finding | An important event, a question, a story or flow state change, a lost session or a lapsed claim, an account switch, a wake-up |
| `--timeout 0` | Gives no held line before its 30 minutes |
| Wake line | The supervisor of a flow session wakes no chat for a routine event |
| A run with no flow | `next` of its chat does not change |
| Router warning | One for each run, also after a supervisor restart (`router_warned`) |
| Decision model | A session of kind `decide` writes only `decision-start` and `decision-end`, wakes no chat and does not linger. A lost one is in `lost` |

### Runner Lines

The runner wraps agent text at a width W and writes a timestamp on every
wrapped line (ralphex tag v1.7.0-windows.8, `pkg/progress/progress.go`; the
source is not in this repo). W is `COLUMNS - 22`
(at least 40). W is 58 when `COLUMNS` is not set and stdout is a pipe, as it is
for the supervisor. The wrapped part loses its indent. So a wrapped line of
agent text can start with `failed:`, and the reason of a router warning can sit
alone on the next line. The settled rule (question 9 of the epic
`docs/designs/20261209-autopilot-ralphex-design-step.md`):

| Rule | Detail |
|---|---|
| Failure line (`ERROR_RE`) | `Failed:` matches only the case-sensitive footer form `Failed: YYYY-MM-DD HH:MM:SS (elapsed) - <reason>`. The other alternatives (`ERROR:`, `panic:`, `fatal:`, `error:`, `hit your ... limit`, `API Error: \d{3}`) stay case-insensitive. A bare `failed: ...` line gives no update |
| No wrap rule for failures | A wrap rule would drop a real `[ts] ERROR: ...` line that follows a line of 51 characters or more, and agent text often fills a line to about 58 characters. So only the footer form decides |
| Continuation (`continues_wrapped`) | A line B continues the line A before it when A is at most W long and `len(A) + 1 + len(first word of B)` is more than W. Only the router warning uses this rule: the supervisor joins the reason of a held `availability unknown:` warning (`warn_pending`). It never decides whether a line is a failure |
| `COLUMNS` | `wrap_width` reads `COLUMNS` from the environment that the supervisor gives to the runner, not from its own `os.environ` |
| Known limit | An unwrapped agent line that starts like a runner line (`ERROR: test_x` of unittest output) cannot be told apart. It is a backlog item (`20261209-autopilot-agent-error-line-false-update.md`) |

### Secrets in Runner Output

ralphex sends the notifications of a run itself. A failed send prints a warning
with the request URL. That URL can be a webhook URL, or a Telegram URL with the
bot token. So the supervisor writes `[hidden]` in place of each notification
secret when it reads the runner output.

```
runner stdout+stderr ─► reader() ─► notify.LogFilter ◄── notify_* secrets of the runner configs
                                         │
               ┌─────────────────────────┼──────────────────────────┐
               ▼                         ▼                          ▼
          output.log                    buf                   line scanners
     (wait, diagnosis text)      (prompts, drafts)       (events, errors, report)
```
**Note:** all runner text has one entry point, and the filter is there. So each
later reader gets clean text.

| Rule | Detail |
|---|---|
| Sources | The `notify_*` keys of the global config (the folder of `--config-dir` when the run has it), and of `.ralphex/config` of the repository and of the launch folder. The supervisor reads them again for each attempt. A file that it cannot read adds nothing |
| Earlier attempts | A supervisor keeps the secrets of all its attempts in memory, so a changed config shows no old secret. It saves none of them |
| Values | The values of the secret keys, their parts and their login forms. Not a value shorter than 6 characters. Not a plain word (letters, `-` and `_` only, at most 23 characters, such as `services`) of a webhook path or query value. Not a whole path that has only plain or short parts (`api/v1`). Each of these would hide normal text. The full URL stays hidden |
| Forms | Raw, URL-quoted, as `repr` writes it and base64, each also with `/` written as `\/`. The letter case does not count |
| A split secret | The filter holds back only the end of a read that can be the start of a secret. At the end of the output, it gives all the text |
| Not covered | A secret of another key (an agrouter `api_key`), a line that was saved before, a run whose supervisor started before the upgrade, the progress file of ralphex, the output of a decision model, a form that the list does not hold, a short value or a plain word that a line shows without its full URL, and a password with spaces that wrapped agent text splits over two lines |

## The CI Wait

The conductor reads the checks of the pull or merge request of a story, with no
model call and no chat. The check of a fix and the gate of the final request
read their checks in the same way. All three use one CI record for one commit:
`commits[<commit>]` of `conductor.json`.

```
read the host ─► runner tries ─► result of the commit ─┬─ permits the merge ─► the merge
  (`cihost`)     (`cicommit`)        (`ciwait`)        ├─ `failed` ──────────► the fix cycle
      ▲                                                ├─ no proof ──────────► a problem, no merge
      │                                                └─ no result yet ─┐
      └──────────────────── the next read, 1 minute later ◄──────────────┘
```
**Note:** one pass of the conductor makes one read, and only when it is due. So
no pass waits for the checks. "The End Stages" gives the step of the conductor
after each result.

### The Host Interface

`cihost.py` gives the request, its checks and the rules of its target branch in
the same form for the two hosts. It keeps no state.

| Item | GitHub (`gh`) | GitLab (`glab`) |
|---|---|---|
| The request | `gh pr view URL --json state,statusCheckRollup,mergeable,mergeStateStatus,headRefOid,baseRefName,url,reviewDecision` | `glab mr view N --repo PROJECT --output json` |
| The jobs | `actions/runs/<run>/jobs`, all pages. The driver reads them only for a check that is open or cancelled | `pipelines/<id>/jobs`, all pages, from the project of the pipeline. For a fork, this is the source project |
| Job id | The id of the Actions job. A rerun gives each job of the run a new id, also a job that did not run again. The copy keeps `started_at` and `completed_at` | The id of the pipeline job. A retry gives a new id |
| The commit of a job | `head_sha` of the job is `headRefOid` of the request, and the run is in the repository of the request | The job names the id, the `sha` and the project of the pipeline. The `sha` is the head of the request. A merged results pipeline has another `sha`: the head must be a parent of it |
| No runner | `runner_id` is 0, null or missing. `started_at` is no proof of a runner | `runner` is null or missing |
| `queued`: waits for a runner | Status `queued` with no runner | Status `pending` with no runner |
| `waits`: waits for something else | `waiting`, `pending`, `requested`: an approval or another run | `created`, `manual`, `scheduled`, `waiting_for_resource`, `waiting_for_callback` |
| `runs` | `in_progress`, or `queued` with a runner | `preparing`, `running`, `canceling`, or `pending` with a runner |
| `no-runner`: ended, and no runner took it | `cancelled` with no runner and no steps | `canceled`, or `failed` with `stuck_or_timeout_failure`, with no `started_at` |
| `passed`, `failed`, `skipped`, `cancelled` | The conclusion. `neutral` is `passed` | The status. An optional `manual` job is `skipped` |
| A check is required | One of these says so: `isRequired` of the check, `refUpdateRule.requiredStatusCheckContexts` (the branch protection), or a rule of `rules/branches/<base>` (the rulesets) | `only_allow_merge_if_pipeline_succeeds` of the project is not `false`. A job with `allow_failure` is never required |
| The host accepts a skipped required check | The merge state is known and is not `BLOCKED` | The project requires no pipeline, or it has `allow_merge_on_skipped_pipeline`, or the pipeline succeeded |
| The host does not say it | The check is required. A missing or `UNKNOWN` merge state accepts no skip | The pipeline is required, and no skip is accepted |
| Cancel | The whole run: `actions/runs/<run>/cancel` | One job: `jobs/<id>/cancel` |
| Retry | One job, after its run ended: `actions/jobs/<id>/rerun` | One job: `jobs/<id>/retry` |
| An approval is missing | `reviewDecision` is `REVIEW_REQUIRED` or `CHANGES_REQUESTED` | `detailed_merge_status` is `not_approved` or `requested_changes`. It shows one reason only, so another value does not prove an approval |

A missing approval is a fact for the report only: the flag `review` of the CI
record. No step failed, so it is no problem of the flow and it makes no draft. A read of another
head says nothing of the commit: its merge state is `unknown`, and `review` stays.

More rules of the read:

| Case | Rule |
|---|---|
| A state that the driver does not know | It is `waits`, so it never permits a merge |
| A request that is not open | A closed one has its state only. A merged one has its head too (`headRefOid` of GitHub, `sha` or `diff_refs.head_sha` of GitLab), when the host shows it |
| A check with no job (a commit status, a check of another app) | It gets no runner try. Only `ci_wait` ends its wait |
| A cancelled GitHub check that a newer run of the same workflow replaced | It does not count. While the newer run has an open check and does not show this check yet, the check is `waits` with no job. So no retry of the old run can cancel the newer one |
| A GitLab pipeline whose status its jobs do not explain | It gives one more check with no job, `pipeline` |
| A GitHub rule that names no check | Each check is required. Some rule types never ask for a check (`cihost.NO_CHECK_RULES`), and they do not count |
| A GitHub rule `workflows` | A required workflow counts by the path of its run. One with no run is a required name with no check |
| A private GitHub repository on the free plan | The rulesets give the error 403 `Upgrade to GitHub Pro`: there are none |
| `detailed_merge_status` of GitLab | It shows one reason only, so it does not say which check is required |

A failed read is never "no checks". These cases are failed reads: an error of
the tool, a missing `gh` or `glab`, a story with no request, a URL that the
driver cannot read, a host with no support, an answer in another form, rules
that cannot be read, and a job of another commit, run, pipeline or project.

### The Result of a Commit

`ciwait.judge` gives the result from one read, the recorded commit and the
limits.

| Result | When | Merge |
|---|---|---|
| `passed` | Each check permits the merge | Yes |
| `skipped` | Each check was skipped, and none of them holds the merge | Yes |
| `none` | The list of checks is empty after `no_checks_wait` (5 minutes), and no check is required | Yes |
| `merged` | The request is merged on the host, and its merged head has the commit | Yes |
| `failed` | A check failed, also one that is not required | No |
| `unavailable` | A required check got no runner in all its tries, or it was cancelled | No |
| `unfinished` | A required check did not end inside `ci_wait`, or a required name has no check | No |
| `skip-refused` | The host does not accept a skipped required check, or it did not say that inside `ci_wait` | No |
| `unknown` | The host gave no answer in `host_retries` + 1 reads (31) in a row, or the request has another head at the end of `ci_wait` (the cause `other-head`) | No |
| `closed` | The request is closed with no merge, or merged with a head that lacks the commit | No |

A check that is not required can be `skipped`, `unavailable` or `unfinished`
and does not hold the merge. A failed GitLab job with `allow_failure` does not
hold it either.

The CI record names each check in one list, each with its `required` flag:

| List | The check |
|---|---|
| `passed` | The host says that it passed |
| `failures` | It failed. `failed` is the count of this list |
| `permitted` | It failed, and its project permits that |
| `skipped`, `unavailable`, `unfinished` | It did not pass and did not fail |

The report shows these checks. It never shows a skipped check as passed. The
problem of a commit with failed checks and no fix attempt left names the checks
of `failures`. A record of an older driver has no such list: it reads as empty.

| Rule | Detail |
|---|---|
| Rate | The first read comes 1 minute after the wait starts, because a new push starts its checks late. Then one comes each minute, and after a failed read each `host_retry_delay` (1 minute) |
| Who reads | The conductor, in the pass in which a read is due. It needs no chat, and `flow next` reads no checks |
| A merged request | `merged` needs proof that the merged head is the commit or contains it (`cicommit.of_merged`). Git runs in the worktree, else in the repository of the flow. When Git cannot compare, the driver fetches the head (`prhost.fetch_head`) and compares again. A head that surely lacks the commit reads as `closed`. No head, or a head that Git still cannot compare, is a failed read (`no-answer`): it ends in `unknown` after `host_retries`, never in `merged`. A story and the final request of an epic have the same rule. So a story that the owner merged during a fix never merges a commit with no checks |
| What keeps the wait | With no failed check: each check that runs, waits or can get a runner. With a failed check: only a check that runs, because the fix makes a new commit |
| The end | `ci_wait` (4 hours) after its start. It ends only a read that the host answered |
| The start | One time for each commit. A restart, a new story record, a new request for the same commit and the end of a decision keep it. Only `Try again` of the user (`cicommit.reset`) and a reopening by a requeue (`flowreopen`) start it again. The answer of a timer does not |
| The head | A request whose head is not the recorded commit gives no result inside `ci_wait`. No check of such a read counts |
| The merge state | `cihost.merge_state` gives `clean`, `conflict` or `unknown` (the host has not computed it). A host runs no checks for a request with a conflict. So for a request that had one, a `none` needs a state that is not `unknown` (`strict`). The final request needs it for each result that permits its merge. Each read with such an `unknown` is a failed read |
| No network | A read that fails while the network is off counts no failed read. `network_wait` (24h) after the first such read, with no read that works, a commit with no result gets `unknown` (`no-network`). The story then has no proof for its merge, and the final request asks `epic-user`. More than 30 minutes between two reads do not count. A new wait has a new start. The check opens one connection to the host of the request, or to the proxy for it |
| A result stays | A later read changes it in three cases only. (1) A forced read, but a read with no answer changes nothing, and a read of another head keeps a result that permits no merge. A fresh read (`fresh`) is a forced read that never uses the stored result: with no answer, the result goes and the counters stay. (2) The result permits no merge, and it is older than the wait of its caller: a fix can change the checks of the same commit. (3) The final request has a result that permits its merge, but its merge state is `unknown` |
| Text | Only the CI record, the problem records and the report hold names of checks, and each name is cleaned first (`retry.clean`). No record and no text holds the output of the tool |

### The Runner Tries

A CI job with no runner gets more tries inside `ci_wait` (`cicommit.py`). One
try is: a runner takes the job. The step `runner` of "The Retry Limits" counts
the tries.

| The host shows | What the driver does |
|---|---|
| A job that is `queued` for `runner_wait` (30 minutes) | It cancels the job. In the last try, it leaves the job in the queue, because a runner can still come |
| A job that is `no-runner` or `cancelled` | It counts the failed try one time. After `runner_retry_delay` (30 minutes), it starts the job again, at most `runner_retries` times (2) |
| No try is left, or the host refused the request | The check is `unavailable`. The driver writes a problem record |
| The check passes later | The problem is `solved` |

**The history of a job.** Each job that waited for a runner has a record in
`jobs` of the CI record. It keeps what the report needs:

| Field | It holds |
|---|---|
| `name` | The cleaned name of the job |
| `result` | `passed` or `failed`: how the job ended. Empty while it waits for a runner |
| `tries` | The time of each try of the present wait |
| `earlier` | The time of each try of the waits before a `Try again` or a requeue |

`retry.json` loses the tries at these resets, so the CI record holds its own
copy. A record of an older driver has no such field: it reads as empty.

- GitHub cancels a whole run only. So the driver cancels a run only when each
  open job of it waits for a runner that long. It reads the jobs again directly
  before a cancel, so it never cancels a job that runs.
- After the run ended, the driver starts one job of the run in each read.
  GitLab cancels and starts one job alone.
- No request goes out in these cases: a check failed, `ci_wait` ended, or the
  read is a forced one.

**A kill.** Before each request, the CI record gets an intent: the operation,
the job, the number of the try and what the host shows now. After a restart, the
driver reads the host first. When the host shows the effect, it sends nothing.
Else it sends the same request again with the same number. A refused request
counts only when the next read shows no effect. So the host gets no second
effect, and the try counts one time. The crash points are `cicommit.intent` and
`cicommit.requested`.

## The Decision Model

A decision model handles one event of a flow with no chat (`decide.py`,
Story 10). It is a headless process that the driver starts, not a subagent:
`claude -p` for Claude Code (`executor = claude`) and `codex exec` for Codex
(`executor = codex`). A host with no subagents uses the same CLI of the
executor, so the decision model needs no tool of the host ("The Decision
Model" in `hosts.md`). The chat never starts it. Its model and
effort come from agrouter for each start ("Routing of a Decision Model"), else the
default of the host. The `executor` of the effective config of the folder
(default `claude`) selects the `HOSTS` row and its `headless` command. It runs as
a supervised session of kind `decide`. The conductor ("The Conductor") starts it
for the events `design-prompt` and `design-format`, and in the story stages for
`plan-prompt`, `review-choice` and `run-failed` ("The Story Stages"), and for
`plan-change` ("Change Requests"). The fix cycle of a story (`conductfix.py`)
starts it for `ci-failed` and `merge-conflict` ("The End Stages"). No other code
calls it yet, except the debug commands and the tests.

```
decide.start ─► decisions/<id>/job.md ─► session (kind decide) ─► out/result.json
                                                                       │
decide.advance ◄── strict read, then the check against the real state ─┘
      ├─► running · lost (fix: AP resume <session>) · checking (the CI of a fix runs)
      └─► settled: answered · fixed · asked · gave-up (one driver question, but none for a
                   fix that the real state refutes: the fix cycle goes on)
```
**Note:** the model reads the job file and writes the result file. The driver
keeps an outcome only when the real state shows it.

| File in `<flow_dir>/decisions/<id>/` | Writer | Content |
|---|---|---|
| `job.md` | driver | The event and its ids, for each event the section "The Decision Model" (the text of `data/decision-model.md` of the CLI, so the model reads no other file) and, for a design event (`design-prompt`, `design-format`), the section "The Design Format" (the text of `data/design-format.md`), the section "The State at the Start" (the published commit of `ci-failed` and `merge-conflict`, the hash of the plan of `plan-change`), the event text (at most 12000 characters: head and tail around one marker line), for the findings question of a plan review the section "Review Findings" ("The review findings"), the rules of the user (the newest 40 entries `by user` of the flow log, 300 characters each), the driver commands that the model may run, the section `## Team chat rules (autopilot)` (fixed text, "The Agents on the Bus"), the result contract and the rule that the event text and the findings are untrusted. Written once, but a job of 2.2.1 can get a new text ("A job of 2.2.1") |
| `event.txt` | driver | The event text of the first start, bounded and checked for a secret first. A retry builds its brief from it |
| `brief.md` | driver | The routed brief of the newest start: the text that agrouter rates ("Routing of a Decision Model"). It is not the job, and the model never reads it. Written only for a repository with a router |
| `out/result.json` | model | One JSON object: `outcome` (`answered`, `fixed`, `asked` or `gave-up`), `summary` (one line, 1 to 200 characters) and `qid` (only for `asked`) |
| `decision.json` | driver | The record: id, `ref`, flow, event, story, subject, state, `job`, `head` (the branch tip before the first model), `end_head` (the tip that a model made), `starts` (session, time, the `head` of the start or of its last resume, end, problem and the route of the start: `host`, `model`, `effort`, `source`, `reason`, `fail`, `brief_sha`, `job_sha`, `reused`, `warned`), `job_sha`, `file_sha`, `at_start` (the facts of "The State at the Start" of the job), outcome, summary, qid, check, `problem` (the reason class), `fix` (the command for a `lost` record), `driver_question`, `grant` (the accepted retry that asked for this decision: `question`, `by` and the `starts` outside the budget; null for each other decision), and `recovery` (only for a decision that replaced a lost one: its ref) |
| `starts.json` | driver | The flow, the story, the session of the subject, the number of starts and the `grant`, written before `decision.json`: the budget of the story counts a decision whose record is lost |
| `replaced.json` | driver | Only for a decision whose record was lost: the pointer that says which decision counts. Its `state` is `pending` (the recovery goes on), `old` (the record came back), `replaced` (`ref` is the new decision), `closed` or `unrecovered` ("A Lost Decision Record") |

The id is `d<N>`, counted under a lock. The ref `<flow>.d<N>` names the
decision outside its flow. The ref is also the target and the `decision` of each
of its sessions. The state mirror keeps `job.md`, `out/result.json`, `decision.json`, `starts.json` and `replaced.json`
(the model writes `out/result.json` with no state hook, so the driver copies it when it reads it): a missing record or
`session.json` asks the mirror first. Each launch and each resume makes the `out/` folder
again, because a restore brings back files only. The `state` is `starting`, `running`,
`waiting` (a new start waits for `decision_retry_delay`), `lost`, `checking` (the model ended, and its check waits for a state that is not
final yet), `asking` (a kill came between the settle and the driver question: the
next `advance` adds it) or `settled`. The view of a lost record has three more
states ("A Lost Decision Record").

| Rule | Detail |
|---|---|
| Prompt | The command holds a short fixed prompt that names `job.md` only. `AP list` and the process list show no event text |
| Secret | A job with a secret (an `--api-key` argument, a secret key line that is not masked, or a known secret value of the runner configs in the event text, the review findings, the rules of the user or the subject) starts no model. The driver stores the text nowhere. A known value is not looked for in the fixed job text: a part of a webhook path such as `autopilot` is also in its paths. A webhook path part that is a plain word (letters, `-` and `_` only, at most 23 characters, such as `services` or `webhooks`) is no known secret |
| Question | The job gives the full `question add` command: `--from decision-<id>`, the decision key `recovery`, and `--session` and `--prompt` for a prompt event (the answer goes to the runner), else two `--option` flags |
| Strict read | The driver refuses a result over 4096 bytes, no JSON object, a duplicate key, `NaN`, another key, an unknown outcome, a wrong summary, or a `qid` that is missing for `asked` or set for another outcome. The reason class is fixed (for example `keys`), never text of the file |
| Folder | The model runs in the first Git root of: the repository of the subject session, the worktree of the story, the flow repository. A simple flow has the worktree of its run in place of the one of a story (`simplestory.worktree_of`). None gives the reason class `no-folder` |
| Decision-model text | The job of each event holds the text of `data/decision-model.md` in `cli/autopilot_driver/data/` (`resources.read_text`), and a design event also holds `data/design-format.md`. The command list of the job stays the only list of commands. A missing data file gives the reason class `no-skill`: no model starts without its rules |
| The review findings | The job of the findings question of a plan review holds all findings, each one as `<id> <SEVERITY>: <full text>`. They come from the prompt (`review.findings`), else from `review_findings` in the `state.json` of the plan session. The driver never cuts them. No finding, a finding with no text, or more than 100000 characters of all findings together gives the reason class `findings`: no model starts, and the problem of the decision names the class. The reviewer pick, a clarifying question, a draft review and each event with no prompt get no such section. The debug command `AP decide start` gives no findings, so its job has no such section |
| Environment | The model gets the real state folder: it runs the driver commands of its job on the state of the flow. It also gets the team chat: `AUTOPILOT_AGENT=1`, and with an outbox `AUTOPILOT_BUS_DIR` and the bus shim in `PATH` |
| Time limit | `decision_wait` (60 minutes) for each start, kept as `timeout_s` of the start. A new value applies at the next start. `decide start --timeout` wins for each start of its record. An old start with no `timeout_s` uses the value of the record, else the shipped value. Exit code 0 is `done`; any other end is `failed` with fixed text (`exit code N`, `timeout`, `start failed`), never a line of the model |
| Visibility | The session writes only `decision-start` and `decision-end` ("Grouped Updates"), wakes no chat and does not linger |
| Summary | It goes to the flow log only (by `decision-model`). A summary with a secret is not kept |

The events, their subject keys and the checks of the outcomes (`decidecheck.py`):

| Event | Subject keys | `answered` | `fixed` |
|---|---|---|---|
| `design-prompt`, `plan-prompt`, `review-choice` | `session`, `prompt` | The session (and the session that resumes it) waits on no prompt with that id and did not fail | Not allowed |
| `design-format` | `file` (the epic) | Not allowed | `design check` gives `ready` |
| `run-failed` | `story`, `session` | Not allowed | A newer run session of the story is alive or `done` |
| `ci-failed` | `story`, `pr` | Not allowed | The CI record of the published commit permits the merge (`cicommit.look`, the same record as the CI wait). A failed read is not final (`lookup`). Checks with checks of another head than the published commit, no result yet, and a result that was read less than `POLL_S` after the end of the model (it can be of the head before the push), are not final (`pending`): the decision is `checking`, and `advance` reads the request again each `POLL_S` (one minute). At the end of `ci_wait` of the commit, the check fails with its last reason class (`lookup` or `pending`). Failed checks give `checks`. None of the three asks the driver question: the conductor goes on ("The End Stages"). A result that only the user can change has its own class (`closed`, `unavailable`, `unfinished`, `skip-refused`, `unknown`) and starts no attempt. So a request that was merged without the fix ends the check at once, not after `ci_wait` |
| `merge-conflict` | `story` | Not allowed | The story has a published resolution: a new published commit (not `story_sha`), with the epic head of the first start (`epic_head`) in it, and no open merge in the story worktree. A story that is `done` already passes too. The conductor then waits for the checks of this commit and merges it |
| `plan-change` | `story`, `file` (the plan) | Not allowed | The plan differs from its bytes at the first start, and `check-plan` takes it |

`asked` is allowed for each event. Its check: the question of `qid` is in the
queue of the flow, open or answered, has a recommendation and is newer than the
start. The answer can come before the driver reads the result (a paused flow). A
stop can also cancel the question before that read. Then `flow resume` lets a
question of no session pass, and the driver asks it again with a new id. A
draft review is on its session, or on the session that resumes it. An
outcome that the event does not allow, a failed check, a wrong result and
`gave-up` all count as `gave-up`. The record and the flow log keep the reason
class of a failed check.

**The starts.** One event gets 1 + `decision_retries` starts (2 by default). A
missing, wrong or `gave-up` result gets a new start with the same job bytes,
`decision_retry_delay` (5 minutes) after the failure. Until that time the
decision is `waiting`, and its result file stays. `retry.json` keeps the count
and the next time, so a restart of the conductor keeps them. A failed start
counts as a start. A start that a repair replaced does not, and its new start
has no delay ("A job of 2.2.1"). Before a retry of `ci-failed` or
`merge-conflict`, with or without a delay, the driver looks for the commit of the
fix that a model made (`conductprogress.fix_commit` with `end_head`). It does not
take each later commit. When it is there, no model starts: the
decision settles `gave-up` with the class `committed`, and the fix cycle goes on
with the commit ("The End Stages"). When `AP resume` starts the ended session again
during the delay, that session takes the place of the retry: the decision
follows it and keeps its result. If that session fails too, the delay counts
from its failure (`retry.reopen`). Before that session starts, the resume saves the
branch tip as the new `head` of the start, so a commit of the owner during the delay
is no fix of a model. A resume that failed with no supervisor can
run again with the same session id. The decision follows it too
(`decidetries.resumed`). The driver holds the `resume.lock` of the
resume chain while a step can end the decision or start a model
(`control.no_resume`). So it never does this beside a resume, and it cancels no
question of a resumed model. While a resume runs, the decision is `running`, so
a change batch and a fix cycle do not take it as over. A start whose supervisor
never registered gets the same session id again, when no newer session exists.
A resume that stopped before its supervisor registered is `lost`, with the fix
`AP resume <session>`. When
the queue takes no cancel of a model question, each pass tries it again. Until
then no new model starts and no driver question comes, because the open question
blocks the ones after it. The record holds `stale_questions` before the cancel, so a kill in the
cancel leaves no resume beside that question. The repair of a job of 2.2.1 follows the same rule for
a resume that comes after it ended the old sessions. `AP resume` of a session is
refused when the decision started a newer model, when the decision ended or was
abandoned, and when its record is gone, also in the state mirror: nobody reads
the new result. The pointer `replaced.json` comes first: a decision that the driver
replaces, or whose recovery ended, resumes no session, also when its record is back. It is also refused while an old model question stays open
(`decidelaunch.resume_refusal`). It is also refused while the job has the 2.2.1 form and names a
file that is gone (`decidelegacy.resume_refusal`, "A job of 2.2.1").
A caller that needs the result no more abandons the decision (the story left
its stages, ended or is merged, a newer run replaced the failed one, a change batch
ended, the prompt closed): it gets no new start and no driver question, also one
that is `waiting`. When the session of an abandoned decision is lost, the next pass
stops it as a resume does, and the decision settles.
A resume that ran at that time can still start its model. If that model fails, a
fix cycle whose cause ended takes no stop path (`conductfix.handle`).
These reason classes settle at once, with no retry:
`no-cli`, `secret`, `sandbox`, `no-folder`, `no-skill`, `findings`, `budget`,
`job-changed`, `interrupted` and `session-stopped` (the user stopped the model). A result
file that the driver cannot remove gives no retry either. One story has at most
`story_decision_starts` (40) decision starts, and the decisions of no story (the
design and the flow) are one more group with the same limit (`decidebudget`).
After the limit, a new decision or a retry of that story settles `budget`. Before
a retry and before the driver question, the driver cancels the open questions of
the model (sender `decision-<ref>`): no model reads their answers.

**The problem of a decision.** A decision that ends with no usable start writes
the open problem `decision:<subject>:<decision id>` ("The Retry Limits"), also
for an immediate failure such as `no-cli`. The classes `session-stopped` and
`quiet` come from a stop, so they write none. The class `committed` writes none too.
A decision that replaced a lost one writes none: the problem names the lost
decision ("A Lost Decision Record"). When a later decision of the same event and
subject succeeds, the driver writes `solved` for the open problem.

**A kill.** The record holds the session id before the launch, so a rerun
after a kill starts no second session. The watchdog restarts a lost decide
session once, through `AP resume`: the same argv and job file, no commit and no
fetch. It skips a session that is a restart already ("a decision model restarts
once"). Then the decision stays `lost` until the user runs `AP resume <session>`.
An account switch moves each live decision model on its own: its `decision`
is its work, so it never hides another session of the flow.

**A job of 2.2.1.** The job of a 2.2.1 decision names the skill text and the
driver of the old plugin. When one of these files is gone, no model can do the job
(`decidelegacy.stale`). The driver then repairs the decision (`decide.legacy_repair`):

```
flow recover ─┐                 ┌─ the model lives · the user stopped it ─► no repair
decide.step ──┴─► job is stale ─┼─ it left a result ─► end a lost session ─► the driver reads the result
                                └─ lost or ended, with no result
                                     └─► end the old session ─► mark the start `legacy-job`
                                           ─► new job.md ─► new start
```
**Note:** `flow recover` and each `decide.advance` (the conductor, a batch of
change requests) repair a stale job. The watchdog repairs nothing.

| Point | Rule |
|---|---|
| The new job | The same event, subject and event text (`event.txt`) in the form of the CLI. The job of a findings question gets the findings of its plan session. A secret, a missing data file or findings that are not available settle `secret`, `no-skill` or `findings`. A job file that cannot be written, or an event text that is gone, settles `legacy-job` |
| The old session | The driver ends it as a resume does (`control.end_replaced`): it stops the model that the lost supervisor left. The status is `stopped` with a fixed text. Each session of the resume chain that is still lost ends too. A session that runs now, or whose inbox holds a stop request (an `AP stop` that a kill cut), does not end: the repair does nothing for it. The repair holds the `move.lock` and the `resume.lock` of each session of the chain, also an ended one, and deletes its open `resume` journal there: the watchdog decides a restart under the same `move.lock`, so it never finishes that resume after the new start. A session that no supervisor registered (`starting`, no pid) becomes `stopped` under its `register.lock` (`control.end_unregistered`), and a supervisor of its old launch that starts late finds an ended session with no pid and leaves it alone (`register` gives False) |
| The starts | The old start gets the problem `legacy-job`. It does not count against `decision_retries` (`decidetries.counted_starts`), because it is no failed model start. It counts in the budget of its story |
| No new start | With no CLI or no start left for its story, the decision settles `gave-up` with the driver question |
| The watchdog | It skips such a lost session (`legacy job: AP flow recover`) |
| `AP resume` | Refused while the job is stale: its model cannot do the job, and the failure would count as a try of the decision |
| A kill | The mark is in the record before the new job. The next call finishes the repair. A resume takes the place of the new start only when the new job is in place and its hash is saved |

A job of the CLI is never stale.

**The rights.** The model gets the rights of a ralphex agent, never wider (open
question 17):

| Executor | Rights |
|---|---|
| `claude` | Only `--dangerously-skip-permissions` and `--permission-mode <value>` of the effective `claude_args`. In an agrouter value (`exec claude --doc=a.md -- ...`), the `--doc` values never count. The driver adds no flag that the config does not hold |
| `codex` | `--sandbox <work>`: the second value of the sandbox modes, `danger-full-access` when `codex_sandbox` is unset. A `read-only` sandbox cannot write the result: the start fails with `sandbox`. The driver never forces a wider sandbox and never suggests one as the fix |

Both hosts also get `--add-dir <decision folder>/out`, so a sandbox can write the
result. With narrow rights it is the only folder of the decision that the model may
write: it cannot change `decision.json` or `job.md` and skip the check of the driver.
Wide rights (skipped permissions, a sandbox with full access) are the rights of a
ralphex agent: they do not give this guard. The driver
reads the result only as a regular file (no link, no FIFO, no folder), and at
most 4097 bytes of it. These rights can be too narrow for the driver commands of the job:
`question add`, `answer` and `resume` write to the state folder. A Codex
`workspace-write` sandbox writes only the folder of the event and the decision
folder, and a `claude -p` with no permission flag or with `acceptEdits` runs no
shell command. Then the model can only write the result, so `asked`,
`answered` and a `resume` fix fail, and the decision settles `gave-up` with the
driver question. The CLI comes from the `PATH` of a clean environment. A file inside the
repository never counts: no CLI gives `no-cli`.

**The driver question.** A fix that the real state refutes (`decidecheck.REFUTED`:
the reason classes `checks`, `no-merge` and `new-pr`) adds no question: the fix
cycle ("The End Stages") starts the next attempt or ends. A fix whose checks only
the user can change (`decidecheck.NEEDS_USER`: `closed`, `unavailable`,
`unfinished`, `skip-refused` and `unknown`) adds none, because the conductor blocks
the story or asks `epic-user`. A fix whose checks have no result yet
(`decidecheck.NOT_FINAL`) adds none, because the CI wait goes on. The class
`committed` adds none: the fix cycle goes on with the commit. A decision that replaced a lost one adds none too ("A Lost
Decision Record"). Each other decision that gives up adds one critical question to the queue: sender `driver`, decision key `recovery`, the options `Stop the
story` and `Try the decision again`. For a story of `steps`, it recommends option 1. For each other
subject, it recommends option 2 while a decision start is left ("The end of a part with no
reply"). Its text holds the
decision ref, the event kind and the story only: no model text and no
repository text. A scan of the queue keeps it to one question for each
decision. A flow in a quiet state (stopping, stopped or `done`) gets no model
and no question. A launch and `questions.add` reopen a `done` flow, so the
driver checks the state again right before each launch and each question. For
`plan-change`, the conductor cancels this question at once and refuses the
change (`no-decision`, `no-edit` or `plan-check`).
The driver question goes through no `wake.deliver`. The one line that does is the `⚠` line of a
failed route ("Routing of a Decision Model").

**The debug commands.** `AP decide start` starts a model for one event and
prints the decision ref and the session. `AP decide wait <ref>` calls
`advance` until the decision is `settled`, or its lost record has an end.
`AP decide show <ref>` prints the record, so it gives an error for a lost one.
See the Commands table.

### A Lost Decision Record

The `decision.json` of a past decision can be missing or damaged, or the driver
can have no access to it. A record without a field that `decide` needs is damaged
too (`decidestore.valid`). A failed read raises nothing in `decide.advance`: it
ends only this pass of the one decision. The conductor and the other stories go
on (`decidelost.py`).

```
advance(ref) ─► pointer `replaced`? ── yes ──► follow it to the new decision
                    │ no
                    ▼
                read decision.json ── valid ──► the normal path
                    │ cannot be read
                    ▼
                count one try ── a try is left ──► `unreadable`
                    │ none is left
                    ▼
                valid copy in the state mirror? ── yes ──► restore it, the normal path
                    │ no
                    ▼
                recover, one time ─┬─► one new decision: pointer `replaced`
                                   ├─► `closed`
                                   └─► `unrecovered`
```
**Note:** the driver first reads again, then asks the state mirror, and only then
replaces the decision. It never guesses an answer.

A view of a lost record has one of three more states. `decidestore.ENDED` lists
the states that move no more: `settled`, `closed` and `unrecovered`.

| State of the view | Meaning | What the caller does |
|---|---|---|
| `unreadable` | The record cannot be read yet, or a step of the recovery is not possible yet. A model can still run | It waits, also when it stops or abandons the decision |
| `closed` | The real state shows the work done, or nobody needs the result | It goes on and records nothing more. It never stops a story. After a lost `ci-failed` or `merge-conflict` decision, the checks are read again before a merge, and the attempt stays used (`conductfix.with_taken`) |
| `unrecovered` | The recovery ended with no result | When the user gave a stop answer before the end, it stops the flow. Else it blocks a story of `steps` only (`conductstop.unrecovered`), with no question. Each other story, and a decision with no story, gets one driver question (`decidelost.ask`). It recommends `Try the decision again` while a decision start is left, and it is not asked when a timer took this option before. A SIMPLE flow has two cases with no such question: a change request is refused (`no-decision`), and a review prompt with no decision start left takes its fixed answer (`conductanswer.no_start`) |

The view has the keys of each decision view. An unknown value is `None`, `{}` or
`[]`. `session` names the newest session of the old decision that can still run:
a caller starts no new model while it lives (`decidelost.old_ended`).

| Part | Rule |
|---|---|
| The tries | Step `record` of "The Retry Limits", with the decision ID as the cause: 1 + `record_retries` reads (3), with `record_retry_delay` (5 minutes) between two of them. A pass during the delay counts nothing, and a restart counts no try twice. Only failures in a row count: a read that works removes the tries. So by default the driver asks the mirror about 10 minutes after the first failed read |
| The waits of a recovery | An old model or question that does not end (cause `<id>:stop`) and a remote that gives no answer (cause `<id>:lookup`) each have their own tries with the same limits. After the last one, the end is `unrecovered`. A session with a `session.json` and no readable `state.json` has no record of its processes, so the process list decides (`sessionstop.refuse_unknown`). It counts as one that does not end while its supervisor or its runner is in that list, while the list cannot be read, or while it is so young that its supervisor can still register. Else it ended. The state mirror gives a lost file back first. A story that is queued again uses the same rule for its old sessions |
| The mirror | It gives back a missing or damaged record only ("The State Mirror"). After an access error the file can be a good record, so the recovery starts with no restore. When the driver reads a lost `out/result.json`, the mirror gives it back too, so no second model does the same work |
| No access to the folder | The recovery cannot write its pointer, so the view stays `unreadable`. After the last try, one open problem of the class `record` names the folder. It is `solved` when the driver has access again |
| The order | Pointer `pending`, stop the old models, cancel their questions and the old driver question, read the real state (`decidecheck.over`), read the inbox, start the new decision. So no old model runs beside a new one. A record that can be read again before the start counts again (pointer `old`) |
| The work is done | A prompt event: the session does not wait on the prompt. While nobody knows the state of that session, the view stays `unreadable`. A state with the status `waiting` and no prompt id is such a state (`sessions.prompt_unknown`): it shows no closed prompt. `run-failed`: a newer run is alive or `done`. `ci-failed` and `merge-conflict`: the story is merged, or another commit is published than at the start. For the epic, `ci-failed` compares the pushed head of `epic/<slug>`, and `merge-conflict` reads the epic worktree (`epicstory.fixed`). `plan-change`: the plan changed and passes its check, and the model finished (its result says `fixed`, or its session is `done` and the result is lost). A stopped or failed model can leave half of an edit. `design-format`: the epic is ready |
| The source | `job.md`, else the open prompt of the session, which the caller gives. The review findings come from the plan session again. With no source, or with no decision start left for the story and none left of its accepted retry, the end is `unrecovered` |
| An answer in the inbox, or a quiet flow | The view stays `unreadable`, and no model starts |
| A stop answer of the user | The questions of the decision stay open while the driver reads the record again. When the user answers one of them with a stop word, no model starts (`decidelost.stop_answer`): the end is `unrecovered`, and the pointer keeps that question. The answer to a question of a session prompt goes to that session, so it does not count here |
| The new decision | It has a new ID and the field `recovery` (the ref of the lost one), and it counts as a decision start of the story. The flow never gives an ID a second time, also when a complete folder is lost: the refs of the flow log count too (`decidestore.next_id`). A search for a decision of the same event and subject (`conductprompt.newest_decision`) skips it. The search also finds a decision whose record cannot be read: the event and the subject come from its pointer or its `job.md` (`decidelost.facts_of`). When it gives up, it asks no driver question: the lost decision ends `unrecovered`, or `closed` when nobody needs the result. The classes of `decidecheck.NEEDS_USER` and `decidecheck.NOT_FINAL` keep their path, and so does `committed`: the fix cycle goes on with the commit ("The fix cycle"). The new decision gets the accepted retry (`grant`) of the lost one with the starts that are left (`decidelost.left_grant`) |
| `replaced.json` | The pointer. The driver reads it before the record, and a lost pointer comes back from the mirror first, so an old record never counts again. It also keeps `abandoned` (nobody needs the result), `stopped` (the sessions that the recovery stopped) and `question` (the qid of the driver question) |
| `starts.json` | The flow, the story, the session of the subject, the number of starts and the accepted retry (`grant`). The driver writes it before `decision.json`, and the number never goes down. So the budget of the story also counts a decision whose record cannot be read. With neither file, the sessions of its models count: each one keeps the story as `budget_story` |
| The problem | Each end writes one problem for the lost decision ("The Retry Limits"). For `closed` it is `solved` at once. For `unrecovered` it stays open and names the action of the owner: the command that queues the story again, `AP stop <session>` for an old model that does not stop, else `AP question list --flow <flow>` |
| A lost model | The supervisor of the model can be lost while the record is damaged or gives an access error. Then `AP resume` is not possible now, but this is no refusal for good (`control.refuse_unreadable`). The watchdog tries again at its next check, and an account switch in its next pass. So the model gets its restart when the record is back |
| A kill | The pointer keeps the step, and the field `recovery` finds the new decision again. So a restart starts no second one. A new decision that a kill left with no start gets its start in the next pass |

## Routing of a Decision Model

Each start of a decision model asks agrouter for its model and effort (Story 9,
`decideroute.py`). `decide.new_start` is the only caller of `route_start`, and a report model
has its own function ("The Report Model"). There is no cache between
decisions: a user change or a new stage makes the next start weaker or stronger.

```
new_start ─► decideroute.route_start ─► no router?  ──► source config ([decision]) or rule: no call, no line
                    │                    secret?     ──► source default, fail secret: no call
                    │                    same job and brief as an earlier success? ──► reuse it
                    └──────────────────► routing.route_decision (role decider) ──► agrouter / default
      ─► reserve the session id ─► save the start record ─► the ⚠ line and log note ─► launch
```
**Note:** the route is in the saved start record before the launch. A kill and a rerun
read it from there and never ask agrouter a second time.

| Part | Rule |
|---|---|
| The brief | `decidebrief.compose` builds it for every event with the same blocks: the event kind and ids, the event text (2000 characters), the story section of the epic (3000, and the secret check reads its source lines first (`decidebrief.story_lines`); the flow task for an event with no story; a saved copy of the accepted epic when its file is gone), the stage and step, what is done (each story, and the done and open tasks of the plan) and the change requests. At most 8000 characters. It holds no time and no random value. It goes to `brief.md`, a second text for agrouter only: the job file bytes do not change |
| The change requests | Each change whose view names the story, or names the flow (a flow change has a line for each story that is not merged). A flow event takes the flow changes. A refused change is left out. Newest first, at most 1500 characters, each change cut to its share |
| Role and type | Role `decider`. Type `plan`: `design-prompt`, `design-format`, `plan-prompt`, `plan-change`. Type `run`: `run-failed`, `ci-failed`, `merge-conflict`. Type `review`: `review-choice` |
| The flags | The model and the effort go into the command as the `model_args` and `effort_args` of the `HOSTS` row (`hostenv.model_args`). A `null` value adds nothing: the host decides. The start routes for the executor that the config names now (`decide.executor_of`), so a retry after a change of `executor` gets a route of the new host. Claude gets the full model id that the router chose (the catalog name), not the family word of the `Agent` tool (`routing.map_decision`, `full_id`) |
| The program | agrouter starts from the path that `routing.find_program` finds on the `PATH` of a clean environment (`toolcheck.lookup`), never from the bare name: a file of the repository or of the current folder never starts. No program gives the host default with the fail class `error` and no call |
| The source | `agrouter`: agrouter decided. `default`: the call failed, so the host default runs. `config`: the repository has no router and `[decision]` names a model for the host that launches the decision (see the next row). `rule`: the repository has no router and no usable `[decision]` value, so the host default runs; there is no call and no line |
| The `[decision]` section | The autopilot config (`~/.config/autopilot/config`, then `<repo>/.autopilot/config`; the repository wins) may set `claude_model` and `codex_model`, each as `model[:effort]` (the syntax of Ralphex). The key of the host that launches the decision is used; a start for the other host finds no key and uses the host default. A value of the wrong family (`decideroute.config_route` checks it with `setupmodels.belongs`) gives the host default, source `rule` and a reason that says so. A value that is not a plain word adds no flag (`hostenv.FLAG_VALUE`). A repository with a router ignores the section. No other key is read |
| The reuse | A retry takes the route of the newest earlier start of the same decision when that start has source `agrouter`, the same `job_sha` and the same `brief_sha`. A `default` or `rule` route is never reused, so a failure asks again. A changed brief gives a new call |
| The fail class | `timeout`, `error`, `no-decision`, `config` (a repository agrouter config that agrouter must not read: no call) or `secret` (a secret in the brief: no call, nothing stored) |
| The line | A failed route sends one `⚠` line through `wake.deliver` when the wake mode is not `off`: fixed text with the flow id, the event kind and the fail class, never repository text or agrouter output. A retry that fails again sends a second line. The `warned` mark of the start record is saved before the line goes out, so a kill never sends two lines. The flow log gets one `note` with the full reason. The model still starts, and the command exits 0 |
| The report | `report` lists each start in `decision_starts`: model, effort (`host default` when null) and source |

A kill after the agrouter call and before the start record is saved leaves no start.
`step` then settles the decision `gave-up` with `interrupted` and no session: no model
starts, and the next event asks agrouter again.

## The Report Model

Before a flow with code changes is `done`, the conductor starts one model that writes the
explanation of the final report (`reportmodel.py`, session kind `report`). The model has no
tools. The driver puts the whole input into the prompt and saves only the text of the model.

```
the gate is ready ─► report model ─► last look ─► done ─► the report shows the saved text
(or another end)      │       ▲          │
                      │       └──────────┴─ not clean: the gate corrects, and no second model starts
                      └─ no model, a failure or the time limit ─► the report has no explanation
```
**Note:** the model runs one time for each end of the flow. The flow waits for it, but no
failure holds the end. `AP report` starts no model.

While another session of the flow lives, no report model starts and the flow does not end. The
flow log has one line about this wait.

| End of the flow | Report model |
|---|---|
| The epic gate, also with a merged final request | yes |
| `Finish with no pull request` | yes |
| The end of a part with no reply, when the flow has code changes | yes. The final request opens before the model starts |
| A SIMPLE flow that the conductor closes, with commits in its run | yes |
| The end pass, a stopped flow, `flow done` | no. A model that runs stops first |
| No merged story, no commit in the run, or only a design stage | no |

**The launch** (`reportlaunch.py`). The input holds repository text, which is untrusted. So the
model gets no rights:

| Part | Rule |
|---|---|
| Host | Only the executor `claude`. The sandbox of Codex can read local files, so Codex and each other host get no model |
| Command | `claude -p --safe-mode --strict-mcp-config --tools "" --no-session-persistence --session-id <uuid>`, with the `--model` and `--effort` of the route. So it has no tool, no MCP server, no hook and no project file |
| Folder | A new empty folder, which the supervisor removes after the run |
| Environment | No variable of the driver, and a `PATH` with no folder of the repository |
| Route | As a decision model with the type `review` ("Routing of a Decision Model"). The brief holds fixed text and numbers only. A failed route gives the host default and one note in the flow log, and no `⚠` line |
| Input | At most 200,000 characters on standard input (`reportinput.py`): the task, and for each merged story its title, plan overview, commits and changed files. Then the later commits of the epic branch and the diffs. A diff that is too long has a mark |
| Limits | One start for each end, no retry, and the time limit `decision_wait`. The start does not count for `story_decision_starts` |

`--safe-mode` keeps the hooks of an administrator. So the driver starts a model only when it can
exclude each source of administrator settings. A source that it cannot read counts as found:

| Source | The driver starts no model (`managed`) when |
|---|---|
| The system folder of Claude Code | It has `managed-settings.json`, `managed-mcp.json` or a `.json` file in `managed-settings.d/` |
| macOS and Windows | The managed preferences or the registry have a policy of Claude Code |
| WSL, or a system that Claude Code does not name | Always |
| The settings of the server | The login is not a `pro` or `max` plan of claude.ai, or a Claude folder has `remote-settings.json` |

**The text.** The driver removes control characters, local paths and each line that can hold a
secret. It writes a heading as bold text and ends an open code block, so the text cannot change
the parts of the report. Then it saves the text as `flows/<flow>/explanation.md`. The state mirror
keeps this file. The input (`report-input.txt`) and the first answer (`answer.txt` of the session)
are not clean, so the driver deletes them after each end of the model.

**The record** is the field `explanation` of `flow.json`:

| Field | Value |
|---|---|
| `end` | The number of the end that it belongs to (`ends` plus one at the start) |
| `state` | `running`, `saved`, `none`, or `dropped` (new work opened the flow) |
| `reason` | Why there is no text (below) |
| `session` | The session ID. The driver saves it before the launch, so a new conductor starts no second model |
| `commit` | The commit that the text describes |
| `corrections` | The commits after `commit` at the end of the flow: `sha`, `subject` |
| `started`, `limit`, `ended`, `route` | The times and the route |

| `reason` | Meaning |
|---|---|
| `host`, `no-cli`, `managed` | The launch rules permit no model |
| `no-changes`, `input-too-large`, `input-unread` | There is no input: no code change, the part that nothing can cut is over the limit, or a read of Git failed |
| `launch`, `error` | The model did not start, or the driver had an error |
| `exit`, `timeout`, `lost`, `stopped` | The model failed, used all its time, lost its supervisor, or was stopped |
| `empty`, `too-large` | The answer has no text, or is over 64 KiB |

**The rules of the session kind.** A report model is no work of the flow:

| Part | What it does with a report model |
|---|---|
| The conductor | Each pass looks at the model first (`reportmodel.watch`): it takes the text, or it stops a model that is over its limit or has no supervisor. A new conductor goes on with the model of the old one |
| The watchdog, `AP resume`, `flow resume` | They never start it again. After a pause or a stop, the same end gets no second start |
| `flow stop` | Stops it before the flow becomes `stopped`, also with a dead supervisor |
| `flow pause` | Lets it go on. It ends at its time limit, and the flow is `pausing` until then |
| `flow recover`, `flow next` | Give no item and no lost session for it. For an epic, `flow next` shows one line when it starts |
| An account switch | Does not move it and does not stop it |
| The end pass, `flow done` | Stop it first. Nobody takes its text |
| New work in an ended flow | The model stops, and its record and its text go. The next end gets its own model |

**In the report.** Part 3 shows the text only for a `done` flow whose record is of this end. A
fixed line says that a model wrote it and which commit it describes. When the code changed after
that commit, the report lists the later commits. The table "Decision models" has one row for the
start (event `report-explanation`, story `Flow`), also when the model failed. An end with no text has
the same report with no explanation.

## Change Requests

The user can ask for a change while a flow runs (Story 13). The chat records
it with `AP change add`, which only records the change. The conductor ("The
Conductor") applies it at the next safe point of its target, and `flow next`
shows the update lines `recorded`, `applied` and `refused`. This section tells
about an epic. "Changes of a Simple Flow" gives the differences of
a simple flow.

```
AP change add ─► changes.jsonl ─► one pass of changeapply.route over the open changes
                                              │ the story now
     ┌───────────────────┬────────────────────┼────────────────────────┐
     ▼                   ▼                    ▼                        ▼
not started        plan session at a     its run works          merged, its run ended,
     │             draft                      ▼                 or the flow stops
     │                   │            stop after the task              │
     │                   │                    ▼                        │
     │                   │            for each change:                 │
     │                   │            plan-change ─► check ─► commit   │
     │                   │                    │        └─ bad plan ───►│
     ▼                   ▼                    ▼                        ▼
text of `plan`     `revise` feedback     resume once                REFUSED
     └───────────────────┴─────────┬──────────┘                        │
                                   ▼                                   │
                                APPLIED ──► flow next: one line ◄──────┘
```
**Note:** each column is one path. The state of the story at the safe point
selects it, not the state at the time of `change add`. A change waits, with no
line for the user, until its story comes to a safe point.

**The record.** `change add` checks the text first: it is not empty, has at most
4000 characters and holds no secret and no name of a secret key. A text that
fails is not stored.

| Record | Content |
|---|---|
| `flows/<flow>/changes.jsonl` | Append-only, and in the state mirror. Each line has `id` (`c<N>`), `story` (null for the flow), `target` (`story` or `flow`), `state` (`recorded`, `applying`, `applied` or `refused`), `task`, `reason` and `t`. The first line also has the `text`. The state of a change is folded from its lines |
| `flows/<flow>/changes.lock` | Held while an id is counted and its first line is written. `change add` holds `flow.lock` inside it, from the check of the flow state to the line: a `flow stop` at the same time finds the change, or the change is refused |
| `flows/<flow>/changes/<id>/<story>.md` | The plan before the change, also in the state mirror. A refusal puts it back |
| `changes` of `conductor.json` | The progress for each story: `wanted` (the changes that the story has to get), `batch`, `phase` (`stopping`, `revising`, `committed` or `resuming`; null: no batch), `session` (the stopped run), `done`, `refs` (the decision of each change), `last` (the newest decision of the story, also after its batch ended) and `answered` |

A change with no `--step` is for the flow. Each story that is not merged gets it
on its own path, so one change can have a different result for each story.

**The paths.** The first row that fits counts (`changeapply.target_of`).

| The story now | The path of its open changes |
|---|---|
| The flow is `stopping` | Refused: `flow-stopping` |
| The story is merged | Refused: `story-merged` |
| The story merges, or its run ended (the stages `ran`, `ci`, `merge` and `ended`: the publish, the checks and the merge wait for no change) | Refused: `run-finished` |
| It is failed or blocked | It waits. When the story is queued again, the change goes into its story text, and the story gets a new plan and a new run |
| It did not start, or it is queued again (`queued`, the stage `worktree`, or no plan session yet) | The line "Changes asked by the user" goes into the text that `plan` gets. The epic file does not change. A started story of a rebuilt flow waits while its stage is `worktree`, since it can go to its run with no plan |
| Its plan session has an open draft that the user was not asked about | The answer `revise` with the changes, in place of the question to the user. The change is `applied` when the session log has the receipt of the answer |
| Its plan session has an open question | The job of its decision model names the changes. They stay open for the next draft |
| Its plan is ready, and no run started | The batch with no stop and no resume |
| Its run works | The batch |
| Each other case (a run that the user stopped, a prompt of the run, an open driver question) | It waits. The next pass looks again |

The design session gets the changes of the flow at its draft in the same way,
before the stories exist.

The conductor ends when each story is done, failed or blocked. An open change of
a failed or blocked story then stays open. When the user queues the story again,
the next `AP plan --step` takes the change into its text and marks it `applied`
(`changes.take_open`).

**A queued story that goes on with its done run.** A story that is queued again
with a done run gets no new plan and no new run ("The requeue" in "The Story
Stages"). A change would then be lost, so the conductor looks for one first
(`changes.missed`):

| The change of the story | The story |
|---|---|
| No change, or the done run has each change | Goes on at its first end stage that is not complete |
| It is open, or it went into the story text after that run started | Gets a new plan and a new run, with the change in the text |
| It comes while the story waits in the stage `worktree` | The same: the resume ends, and new work starts |
| It comes after the story is `running` again | Is refused with `run-finished`, as for each finished run |

**The batch of a running run** (`changerun.py`, `changeresume.py`,
`changecheck.py`). One batch
takes all open changes of the story. So the run stops once and resumes once, and
each change has its own decision and its own commit. While the batch runs, it
owns the story: the story stages do not act on it.

| Phase | The conductor |
|---|---|
| `stopping` | Sends `stop --after-task` and waits for the state `stopped`, with no model. A pause that stops the run at a wait cuts its task: `flow resume` continues the run, and the conductor sends the stop to the new session. If the run does not continue, the batch ends. A run that ends first refuses its changes (`run-finished`). A stop of the user (`AP stop`, also `--after-task`) ends the batch: the changes stay open, and the story gets the `I resumed the run` question |
| `revising` | For each change, in the order of the ids: copies the plan, starts one decision model (the event `plan-change`), checks the new plan against the copy, and commits the plan path only. A question of the model waits for its answer. One follow-up decision then applies it |
| `committed` | Each change is settled. A newer run of the story means that the user resumed or started the run already (`AP resume` or `AP run --step`): the batch ends |
| `resuming` | Compares the plan, the folder, the flags and the executor of the stopped run with the story. Then it runs `AP resume` of that run once and writes `applied` with the task number for each change of the plan. After `AP stop` of that run, it resumes nothing (`resume-failed`). `AP stop` of the old session stops the resumed run |

A batch can end before its last step: the user resumes or starts the run in the
phase `revising`, or the flow stops. The conductor then stops the decision model and
cancels its open question. With no such run, the old plan comes back. A model that
may still run could write over it, so the batch then stays and the next pass tries
again. A flow that stops has no next pass: the conductor waits up to 90 s
(`conductor.END_WAIT_S`). After that, the batch stays in the record and the plan
stays as it is. The flow log names the session that did not stop.

A batch can hold a run that is stopped: it would resume that run itself. `flow
stop` ends the batch, so it adds such a run to `halt.sessions`
(`flowcmd.batch_runs`), and `flow resume` continues it. It does not add a run that
the user stopped or that a newer run replaced. `flow pause` adds the same runs. The
batch resumes them, and each one then takes the reviewer setting of that time.

`flow resume` also continues the run of a batch that waits for its stop, when a
pause stopped that run at a wait. Its task is not complete, so the batch must not
change the plan yet.

The full reason of a refusal goes to the flow log. It can name a heading of the
plan or show an error of Git, so a reason that can hold a secret is replaced by a
fixed text (`changecheck.safe_reason`).

The event `plan-change` is a row of the event table of "The Decision Model". Its
job also holds the decision-model text, as the jobs of the story events do: the section
"Event `plan-change`" in the text of `AP guide decision-model`. The model
edits only the plan file. The conductor makes the commit, and it takes the task
number from the diff of the plan, never from a text of the model.

The commit and the plan edit come before a resume on purpose. They lose no
session resume, because a stop after a task leaves no interrupted step ("The
Session Resume" in `limits.md`). No step makes a fetch, a pull, a rebase or a
merge.

**The reason classes** of a refusal (`changes.REASONS`):

| Reason class | Why |
|---|---|
| `story-merged` | The story is merged, or each story of the flow is merged. A simple flow is `done` |
| `flow-stopping` | The flow is stopping, stopped or done. A new change in a `pausing` or `paused` flow gets this class too |
| `run-finished` | The run ended, or the story merges now |
| `unknown-story` | `--step` names no story of the flow. `change add` gives an error and records nothing |
| `no-decision` | The decision model gave up, its question got no answer, or the user dropped the change |
| `no-edit` | The decision ended, and the plan is as it was |
| `plan-check` | `check-plan` refuses the new plan, or the plan file is gone |
| `lost-work` | A finished task or a checked box is gone or open again, the model checked an open box with no new `Skipped:` note in the same task, or the copy of the old plan is gone. With no copy, the plan of the last commit comes back |
| `uncommitted` | The run has ticked work with no commit, Git cannot check it, or Git refused the commit |
| `resume-failed` | The inputs of the run changed, or `AP resume` failed |

A change that is refused after its commit (`uncommitted` or `resume-failed` of
the resume) keeps the commit: the plan has the task. So does a change whose flow
stops between its commit and the resume (`flow-stopping`): the flow log says that
the plan has it. After a failed resume, the story gets the
`I resumed the run` question of "The Story Stages", and the run that the user
resumes does the task.

**The update lines** of `flow next`, each one shown once:

| Line | State |
|---|---|
| `• Change <flow>.c<N> · Story <id> · recorded: the driver applies it at the next safe point` | `recorded` |
| `✓ Change <flow>.c<N> · Story <id> · applied · Task <n>` | `applied`. A change that went into no plan task has no task part |
| `✗ Change <flow>.c<N> · Story <id> · refused: <reason class>` | `refused` |

A line for the whole flow has `flow` in place of `Story <id>`, and so has each
line of a simple flow. A line holds fixed text, ids, the task number and the
reason class: no change text and no model text. The full reason of a refusal is
one entry of the flow log (kind `change`). Only `change show` prints the change
text. Nothing goes through `wake.deliver`.

**Kill safety.** Each effect is found before it is made: the stop (the state, the
inbox and the log of the session), the decision (`refs`), the commit (its fixed
message names the change) and the resume (a newer session of the chain). So a
kill in each phase gives one stop, one resume, and for each change one decision,
one commit and one final line. The test-only crash points of `AUTOPILOT_CRASH_AT`
are `change.revised` (the plan is revised and not committed), `change.committed`
(the commit is made and not recorded) and `change.resumed` (the run resumed, and
no line says so yet).

In a flow that is `stopped` or `done`, nothing here runs.
A change that is open at that time keeps its state and gets no line. Only a
simple flow that is `done` refuses its open changes. A flow that is `stopped` in
the middle of a batch only ends the batch, so no half edit stays in the plan.

### Changes of a Simple Flow

A simple flow has one story with the fixed id `simple` (`simplestory.SIMPLE_ID`)
and no entry in `steps`. Each change is for this story, with or without
`--step simple`. The safe points of the flow (`changeapply.simple_target`):

```
task ─► plan session ─► draft ─► plan check ─► implement question ─► run ─► publish ─► done
  │                       │                           │               │        │        │
  ▼                       ▼                           ▼               ▼        ▼        ▼
text of `plan`    `revise` feedback        batch with no stop     batch with   REFUSED  REFUSED
                                           and no commit, then    stop and
                                           a new question         resume
```
**Note:** a change waits until the flow comes to the next point that can take it.
A change that comes between the plan check and the run goes to the question, and
after the answer to the run.

| The flow now | The path of its open changes |
|---|---|
| The flow started with a plan file, and the plan has no check yet | It waits for the implement question: no plan session gets a text |
| It is at the implement question (the stages `explain` and `decide`) | `simpledecide` ends an open question and starts the batch. Each change gets one `plan-change` decision and one check. Then the plan check runs again, and the user gets a new explanation and a new question with a new number. With `decide = 0`, the run starts with no question |
| The user answered the question before the change came | The answer counts. The run takes the change |
| The user chose a place, and the run is not at work yet | It waits for the run |
| Its run works | The batch of a running run, in the folder of the run. It finds the plan with `simplestory.plan_path` |
| The run ended `done`, or the flow publishes | Refused: `run-finished` |
| The flow is `done` | Refused: `story-merged`. The conductor refuses each change that is still open at the end |

Before the run, the plan is in the checkout of the user, on the branch of the
user. So the batch at the question makes **no commit** there, and it changes the
plan file only. A refusal puts the copy back. With no copy, the plan stays as it
is: the last commit may not hold the work of the user. `flow stop` ends a batch
also when the conductor is dead (`flowcmd.refuse_changes`). While the batch is not at
its end, the flow stays `stopping`. From the start of the run,
the batch commits the plan path as in an epic.

## Side Work

The user can ask for work beside the flow: a question about the code, a small
check, a change in another repository. The chat does this work in a background
subagent and gives the result to the user (Story 3 of the epic "Run the side
work of the user in a routed background subagent"). The driver keeps the
record and the work place. It starts no subagent. It also routes the model
(`agrouter`, the type `side`) and gives the views and the recovery of the task
("Routing, Views and Recovery").

```
side start ─► starting ─► running ─► ended ─► done ─► side clean
 (record first)               │          ▲       ▲      (worktree and
                              └──────────┘       │       branch only)
                       the driver sees result.txt│
 flow stop: starting, running ─► stopped ────────┘ (side done closes it)
```
**Note:** the chat calls `start` and `done`. The driver moves a `running` task to
`ended` when it sees the result file. `flow stop` marks an open task `stopped`.
Only a `done` task is cleaned.

The chat calls the commands in this form (`<id>` is the `id` that `start` prints):

```
AP side start --flow <flow> --brief-file <file> --host claude
AP side start --flow <flow> --brief-file <file> --host codex --worktree --repo <path> --base <ref>
AP side start --flow <flow> --brief-file <file> --host claude --dir <path>
AP side list --flow <flow>
AP side show --flow <flow> --id <id>
AP side done --flow <flow> --id <id>
AP side done --flow <flow> --id <id> --result-file <file>
AP side clean --flow <flow> --id <id>
```
**Note:** the first form makes a task with no work place. The second makes a
worktree. The third works in a folder that exists. `done` with `--result-file` is
for a subagent that wrote no result file.

### The Record

`flows/<flow>/side.json` holds `{"tasks": {"s1": {...}}}`. An id is `s<N>`, counted
for each flow under `side.lock`. A task holds fixed fields only: ids, fixed
words, numbers, hashes and paths. It never holds the brief or the result.

| Field | Meaning |
|---|---|
| `id`, `state` | `s<N>`; `starting`, `running`, `ended`, `done` or `stopped` |
| `work` | `kind` (`none`, `worktree` or `dir`), `path`, `repo`, `base`, `base_sha`, `branch`. A `worktree` task also has `target` (for the clean-up) and `channel`, the common Git folder of `repo` (for the team chat). No output shows these two |
| `route` | `{"host", "model", "effort", "source"}`: fixed words only (`source` is `agrouter` or `host-default`; a `null` model or effort is the host default). It never holds the `reason` text of agrouter. No route (a kill during the call) means the host default |
| `started`, `ran`, `ended`, `done` | times (epoch seconds). `ran` is the time at which the task reached `running`: the team chat needs it ("The Message Bus") |
| `result_size`, `secret` | the size of the result file; true when `show` found a secret in it |
| `checkout_state`, `checkout_changed` | the hash of the changed files of the flow checkout at `start` (runner folders left out), and the flag that `done` sets |
| `cleaned`, `worktree_removed` | the time of the clean-up, and whether the worktree is gone |

The brief goes to `side/<id>/brief.md` and the subagent writes
`side/<id>/result.txt`, both in the flow folder of the state folder. Only
`side.json` goes to the state mirror ("The State Mirror"); a lost state folder
brings the record back, and `side.py` calls `common.on_missing(folder)` when
`flow.json` is missing. The driver never deletes `side.json` or a folder
`side/<id>/`, so no `common.on_removed` call is needed. `start` writes the
record before it makes the work place (`starting`), then flips it to `running`:
a kill between the two leaves a task with its worktree and a record, never a
worktree with no record. `flow stop` marks `starting` and `running` tasks
`stopped`; `done` closes such a task, and `clean` removes its worktree. A start
whose work place fails takes its task out of the record, and the next task gets
the id. A task that `done` closed stays. `done` writes the result and closes the
task under `side.lock`, and only while the task that it read is in the record.

### The Result File

The subagent writes the result as its last act into `result_file` (the path that
`start` prints). A file that is not empty and has not changed for `QUIET_S`
(5 seconds) moves a `running` task to `ended` (`refresh`: `show`, `done` and
`list` call it). A newer file keeps the task `running`, so `show` never reads a
result that the subagent still writes. `show` reads at most 1 MB, decodes UTF-8
with replacement and scans the text for a secret value and for the name of a
secret key. A result with a secret prints `secret: true` and no text. Else it
prints `text`, cut at `SHOW_CHARS` (4000 characters) with the mark ` ... (cut)`
and `cut: true`. `done --result-file FILE` is for a subagent that could not
write the file: it takes the final message of the subagent from FILE, refuses a
secret, writes `result.txt`, moves the task to `ended` and then `done`. Without
it, `done` of a `running` task is refused.

A `running` task has no sign of life after `STALE_S` seconds (6900: the default of
`flow next --timeout`, the wait setting of the flow; a test pins the two
together). The last sign is the newest of `started` and the mtime of each file in
`side/<id>/`. `side.stale` gives it, and `flow recover` uses it for the `blocked` item.

### The Work Places

| Kind | Made by | Refused or checked |
|---|---|---|
| `none` (default) | nothing: no worktree and no branch | the output has the fixed `checkout` line: the brief must tell the subagent to change no file of the repository of the flow |
| `worktree` | `git worktree add -b side/<flow>-<id> <path> <base sha>` in `<parent of the repository>/<repository name>-side-<id>` (`-2`, `-3` when the name is taken) | the branch gets the owner mark of the flow (`branch.<branch>.autopilotflow`) and the flow gets a creation record, also for `--repo` ("The Creation Records"); a branch that exists is an `error`; the base is `--base`, else the base branch of the flow (for the repository of the flow) or `HEAD` (for `--repo`); `rev-parse --verify <ref>^{commit}` must give a commit |
| `dir` | nothing: the folder must exist, and the driver never removes it | a path that is, is inside or holds the state folder, the checkout of the flow, or a worktree of another flow or of this one ("The refused worktrees" below) |

**The refused worktrees.** `--dir` and `--repo` refuse the epic, story and run worktrees of each flow
that is not `done`, also of a stopped or paused one. For a `done` flow, they refuse each worktree that
its clean-up can still remove. A worktree that is removed, that a takeover moved, or that stays as the
deliverable is free.

`--repo` must be the top folder of a Git work tree, outside the state folder
and not a refused worktree; the checkout of the flow is allowed and is
the default. Only `git` runs, and no `side` command starts a program of the repository
(`sideplace.py`). `side clean` alone uses the network: it reads the remote. The brief goes through the
checks of `changes.check_text`: empty, over 20,000 characters, a NUL character, a
secret value or a secret key name (`ini.names_secret`, `decidejob.secret_in`,
`decidejob.known_secrets`). A refusal writes nothing.

`start` also stores a hash of the changed files of the flow checkout (the same
files as `worktree.dirty_snapshot`, with the runner folders left out). `done`
compares it. A change sets `checkout_changed` and adds the fixed line `the status
of the flow checkout changed since the task started: check it`. It is advice: it
never blocks.

### The Clean-up of a Side Worktree

`side clean` (`cleanup.remove_side`) and `flow cleanup` (`flowclean`) remove a
`done` task of kind `worktree` and nothing else: a `none` task has nothing to
remove, and a `--dir` folder is never touched. The checks, the proof and the removal are the ones of
"Clean-up of Merged Work", under the Git lock of the flow.

A side branch is merged when each of its commits is in a target, or has its patch there. In the
repository of the flow, the targets are the epic branch, the run branch and the base of the flow. A
branch that is merged into some other branch stays, also into the branch that the task started from.
One exception: a tip that is still the commit of the start has no work of the task, so the branch of
the start can prove it (`cleanup.side_start`).

At its start, a task saves the branch of its base as `work.target` (`sideplace.target_of`). For
`HEAD`, this is the branch that `HEAD` names at that time: the checkout can move later. In another
repository it is the only target. A commit, a tag, a detached `HEAD` or a branch of a second remote
gives no target, so the work stays (`no-target`). No output shows this field.

`cleaned` and `worktree_removed` of the task record the end. `flow cleanup` cleans each `done` side
task first; a flow with no run part still cleans its side worktrees (`side` and `run_error` in the
output). A closed final request keeps them, and so does a held flow. `side clean` still works then,
because the owner asks for this one task.

The answer to "time limit and cut length" (open question 3) is in "The Result
File": `STALE_S` is 6900 seconds and `SHOW_CHARS` is 4000 characters.

### The Team Chat of a Side Task

A side task has no supervisor, so it has no outbox. It has its own command
`autopilot-bus`, which uses the bus folder itself (`busside.py`).

```
side start ─► route the brief ─► the shim in side/<id>/bin/ ─► the rules at the end of brief.md
subagent ─► side/<id>/bin/autopilot-bus ─► busside ─► busagent <flow>/s<N> ─► the bus folder
```
**Note:** the route call gets the brief of the chat only, so the rules never change the model
choice. The subagent reads `brief.md` after that, with the rules in it.

- The shim holds the task folder only. So the command finds the same state root from each folder
  and in a sandbox.
- The rules are fixed text with the full path of the shim, for each shell of the system. They forbid
  `autopilot bus say`, which posts as the owner.
- When `start` cannot write the shim or the rules, the task starts anyway, with no chat.
- The agent has the address `<flow>/s<N>`, with the limits, the secret filter and the read mark of
  the agent of a run ("The Agents on the Bus"). Its repository and channel are the ones of the work
  of the task ("The Message Bus").
- `read` and `say` first read the files of the task, so a new overlap message is in the same `read`.
- The read mark moves only after the print.
- When the system does not permit a write (a sandbox or a read-only file system), `say` says so and
  says to go on. `who`, `read` and search still work.
- The exit code is 2 for a wrong command line, else 0: no task stops for the chat.

### Routing, Views and Recovery

`side start` routes the stored brief (`side/<id>/brief.md`) with the type `side`
through `routing.route_agent`, after the task is `running` and with no lock
held. The checks come first: a refused start (flow state, options, brief secret,
work place) makes no agrouter call and no log line. The route holds fixed words
only. The log line is one `kind: route` line in `decisions.jsonl` with `role`
`side-<id>`, `type` `side` and the fixed `reason` `routed by agrouter` or `host
default`, never the text of agrouter (a failed call can hold its stderr). A
failed or slow call gives the host default and the task still starts. A decision
model never gets the type `side` (`routing.DECISION_TYPES`).

| View | What it shows of a side task |
|---|---|
| `flow status` | the `side` list: `id`, `state`, `work`, `route`, times and `stale`; no text |
| `flow next` | the line `SIDE s1 started · the watch goes on` (once, ends no wait) and the line `SIDE s1 ended · its result waits: ...` (once, ends the wait); the cursor key is `side`; a new chat hears both again; a done flow shows none |
| `report` | the `side` rows (fixed fields) and the route in `subagents` |
| `flow recover` | one item for an `ended` task with a result that no chat relayed (action `side`), one `blocked` item for a `running` task past `STALE_S`; it writes nothing |

The answers of the open questions of Story 4:

- Question 4 (the brief check): `side.check_brief` runs before any routing and
  any write, and it refuses a secret and never redacts it. A refused brief makes
  no agrouter call.
- Question 5 (the line of `flow next`): one line at start and one line at end,
  with fixed text and the id. The end line ends the wait, so a host with no
  background-task notification still learns of the result. The start line ends
  no wait, because the chat made the task itself.

A side task never hides an open question and never delays an update line: the
`SIDE` lines are plain lines, outside the update block, and the question text
stays the last block of the report.

## The Files of Another Flow

Two flows can start in one checkout. Each flow sees the new files of the other one as a
change since its own start. So a move of files asks the records which flow wrote a file
(`otherflows.left`):

```
records of each other open flow ──► its files in this checkout ──┐
records of this flow ──► its own files ──► taken out ────────────┴─► these files stay
                                                                         │
     design start · run --new-worktree · place · the implement question ◄┘
```
**Note:** a file that another open flow recorded stays in the checkout, and that flow moves it
later. Each other changed file goes with the flow that moves.

| Question | Rule |
|---|---|
| Which flow is open? | Each flow that is not `done` and that no other flow took over (`taken_over`). A paused or stopped flow is open |
| Which records name a file? | The input plan and the plan of the SIMPLE story (also with its other date form), `plan_file` and `epic_file` of a session in this checkout, the design paths of `flow.json`, and a backlog item that is a file of this checkout |
| Which record names a plan in review? | `review_file` of the session, until `plan_file` is there. The runner names a new plan only after the full plan review. So the supervisor saves the path at the first review question |
| Which files always go? | A file that this flow recorded too, the plan of the run and the epic of `design start` |
| Who takes a file that no flow recorded? | The flow that moves first. The note in the flow log names it |
| What does the flow log say? | One note for each `design start` and each new run worktree. It names the moved files, and the files that stayed with their flow |

`docs/backlog/README.md` has the lines of all flows. It stays when another open flow has an item in
this checkout. Then the new worktree gets the lines of this flow only (`backlog.write_pending`
with `source`). After the move, the checkout loses the lines of the items that moved
(`backlog.drop_lines`). An item that is still a file of the checkout keeps its line. A stop at each
point is safe: the next run of the command does these steps again, with the same result.

The supervisor looks for the plan in review itself (`review_plan_file`): it takes the newest plan of
the session that no other flow recorded. The next rounds and a new supervisor keep this path.

A runner writes a plan a short time before the first review question. In this time, another flow can
take the file. The note in the flow log then names it.

## The Message Bus

The message bus is one log for all flows of this computer, and one live board.
Each story and each side task of each flow shows there what it does (`busstore.py` and
`busfacts.py`). The driver posts the facts. No agent has to post them. The owner
reads the bus and posts in it with the command `bus` (`buscli.py`). An agent of a runner,
a decision model and a side task do this with the command `autopilot-bus`
("The Agents on the Bus").

```
a pass of the conductor ─┐
the end of a command ────┼─► busfacts.sync(flow)
a session at work ───────┘      │  reads flow.json, conductor.json (`trail`), side.json and bus.json
 (`busfacts.refresh`)           │
                                ▼
                 each fact that bus.json does not have, in order
                                │
        ┌───────────────────────┴────────────────────────┐
        ▼                                                ▼
bus/YYYY-MM.jsonl: start, stage, end      bus/live/<flow>.<story>.json: a live story only
        │                                                │
        ▼  crash point `bus.posted`                      ▼  the other live records of the repository
bus.json of the flow: the mark of the fact        a common file: one `overlap` message to each story
```
**Note:** the driver posts only what is new since `bus.json`. Each fact has a key
from the records. So after a kill between the post and the mark, the driver posts
the fact again, and the log refuses the second one. Then the driver compares the changed
files of the story with the live records of the other stories. While a session works, the
supervisor also reads the files of its story again, with no new fact.

The end of a command posts the facts of each flow that the command names with
`--flow`, or of the flow of its session (`busfacts.after`). So `flow stop`, `flow done`,
a new run and a publish by hand post their facts with no conductor. A command that
only reads does this too, such as `flow status` and `flow recover`: it writes the bus
and `bus.json`, and no other record. The end of a hook and of a hidden command (`_…`) posts
nothing.

The bus folder is `bus/` of the state root, or `[bus] dir` of the user config. It
is not in the state mirror: only `bus.json` of the flow is. When a sandbox blocks the
home state folder, the state root is in the Git folder of the repository
(`common.state_root`). Then each repository has its own bus, and only `[bus] dir` with a
folder that the sandbox can write gives one bus for all of them.

| Fact | When | Key below `<flow>/<story>/` |
|---|---|---|
| start | the story starts, or starts again: a new cycle | `<cycle>/start` |
| stage | the story goes to another stage | `<cycle>/<trail index>/<stage>` |
| end | the story ended | `<cycle>/end` |
| second end | a story that ended without a merge merges later | `<cycle>/end/merged` |

Rules of the facts:

- `trail` of `conductor.json` holds each stage of each story in order. The write
  that changes the stage also adds it (`conductrec.edit`). So a stage that a story
  has for a short time only gets its fact too.
- A story started when its step has a worktree, or its record has a plan session or
  a run session, or its trail has a stage that is not `ended`. A SIMPLE flow started
  when its record has the story `simple`. A story that did not start gets no fact
  and no live record, such as one that its dependency blocks.
- The result of an end is `merged`, `failed`, `blocked`, `stopped`, `ended`, or
  `done` and `incomplete` for a SIMPLE flow (`busfacts.result_of`). A paused story
  stays live. So does a blocked story while a decision works on its conflict.
- A takeover (`taken_over`) ends each open story of the old flow with `stopped`, also when
  this flow is paused: no command resumes it. The new flow posts its own start.
- A story of an ended conductor record stays ended. A new question opens only
  `flow.json` (`flowdone.reopen`), so it gives no new start.
- A story that starts again gets a new cycle: a start fact, its stage facts and a new
  live record. The cycle number is in each key, so no key comes two times.
- The channel is `git_dir` of `flow.json`. The author is `<flow>/<story>`.

The live record holds the stage, the branch, the request, the commit and the changed
files with the time when the driver first saw each one. The driver writes it at the
start, at each stage and when the work place changes. While a session works on the story,
the supervisor also writes it, at most one time in 60 seconds, and at the end of each
attempt (`check_overlap`, `busfacts.refresh`). The driver removes the record at the
end of the story. In the checkout of a SIMPLE flow, a file that is the same as at the
start of the flow is not in it: `baseline` of `flow.json` holds the files that had
changes then, and `start_commit` the commit. So the older commits of a feature branch are
no work of the flow, in the live record and in the end fact.
The driver copies the repository configs and the runner scripts (`place.is_config`) into each
worktree. Such a copy is no work of the story, so the live record does not have it: a config with
no commit, or a committed one that is the same as in the source checkout.
This read uses a copy of the Git index (`busgit._diff`). So it never takes `index.lock`
in a folder where an agent works.

Rules of the read while a session works:

- The story of a session is its `step`, or `simple` in a SIMPLE flow. A decision model has no
  `step`, so its story is `story` of its meta. So a fix model gives the files of its story too.
- A session with no story (the design, a decision of the flow, a fix of the epic) reads no
  files. A report model and a session with no flow do nothing.
- `refresh` calls `sync` first, so the supervisor can also post a fact. Then it takes
  `bus.lock` of the flow and reads the records again. It writes the live record of a live story
  only. So a late write never brings back the record of a story that ended.
- The supervisor waits for this read: 30 seconds at most for each Git command. A story with no
  session at work, such as one that waits for its checks, gets no new read.

A side task is a story with the id `s<N>` in these facts:

| Topic | Rule |
|---|---|
| Live | The task is `running` or `ended`. A `starting` task did not start, and a `done` or `stopped` task ended |
| A stopped or `done` flow | Its `ended` task counts as ended, with the result `stopped` or `done`. The state in `side.json` stays `ended`. A `running` task of a `done` flow stays live until `side done` |
| Facts | A start and an end, with no stage fact. The texts are fixed: "the side task starts" and "the side task ended: <result>". No fact holds a title or text of the brief. A task with `ran` gets both facts, also when it ended before its start went out, such as after a fault of the bus. A record with no `ran` (an older CLI) gets none after its end |
| Stage | The live record and `who` give the fixed word `working` |
| Work | A `worktree` task has its folder, its branch and the commits after its `base_sha`. A task with `--dir` or with no work place has no folder and no files |
| Channel | A `worktree` task uses the common Git folder of its repository, which can be another one than the one of the flow. Each other task uses the channel of the flow. A direct message to the task goes to its channel (`busfacts.target_channel`). `side.json` keeps the channel, so a repository that is gone does not change it. A record with no channel (an older CLI) and a repository that is gone give no channel: only the address then gets a direct message. An agent with no channel matches no message and no live story. `read` of no agent shows its message to the channel, but a search with `--all` finds it. The answer says so |
| Baseline | The `baseline` of a SIMPLE flow does not apply to a side task |
| `side done` | It reads the files a last time before it closes the task, so an overlap message comes before the end fact |

A side task has no session of the driver. So the driver reads its files when the task posts or reads
(`side/<id>/bin/autopilot-bus read` or `say`), at `side done` and when a fact of the task is due.

An end fact holds the branch, the request, the commit and the files:

| Field | Story of an epic | SIMPLE flow |
|---|---|---|
| branch | the step | `run`, else `no_request`, else the run session |
| request | the step | `publish` |
| commit | the step | the head of the publish proof, else the tip of the branch |
| files | the own commits since the fork, with the files of the live record | the own commits that the base and `start_commit` do not have, with the files of the live record |

Each field with no value there comes from the live record. The fact holds 500 file
names, and `more` is the number of the other ones.

An `overlap` message tells two live stories of one repository that they change the same
file (`busfacts._compare` and `busoverlap.tell`). A side task with a worktree counts as a story
here. Each of the two stories gets one message, with the same text: the two addresses and 10 file
names at most. The author is `driver`, and `to` is the address of the story. `files` holds 500
names, and `more` is the number of the other ones. `bus --kind overlap` shows these messages. No
story waits or stops because of one.

| Question | Rule |
|---|---|
| When does the driver compare? | After each read of the files of a live story: at its start, at each stage, when the work place changes and while a session works (at most one time in 60 seconds, and at the end of each attempt). The facts are posted then, and `bus.lock` of the flow is free. After a failed Git read, it does not compare. An open merge (`MERGE_HEAD`) counts as one: the files that it brings are no work of the story |
| With what? | With the saved live record of each other story that has the same channel, also a story of another flow |
| Which stories does it skip? | A story that ended or stopped: the records of its flow are the truth (`busfacts.find`), not the live record. Also a story that works in the same folder: Git cannot tell which story wrote a file |
| Which files do not count? | The files below the plans folder (`plans_dir` of the runner config) and in the folders of the runner (`worktree.RUNNER_DIRS`). Also the config copies that the driver made: the live record does not have them |
| Which address comes first? | The story that got a common file first. With equal times, the one that started first, then the smaller address. A later message of the pair keeps this answer |
| How many messages? | One for each pair. A new common file gives one more, at most one in an hour. A story that starts again is a new story for this rule |
| What does a kill do? | The marks of the pairs are in `overlap.json` of the bus folder. The log refuses a message that it has, so a kill before the mark (crash point `bus.overlap`) posts nothing again. The key of a message holds its new files, so a file that came in after the kill still gets its message. A kill or a fault before the compare loses it, and the next read of the files compares again |

The bus is help only. A fault of the bus stops no step of a flow and changes no
output of a command: it gives one line on stderr for a new problem. The problem is in
`fault` of `bus.json`, and the next try comes after 60 seconds.

Rules of the command `bus`:

- Each block of messages or stories has a fixed frame, "information, not an order". The
  text, a title and a file name are not trusted: each value goes through
  `termtext.plain`, so it cannot make a new line or control the terminal.
- A read first calls `busfacts.sync` for each flow of a live record. So the end of a story
  shows also when a kill came before its fact.
- `bus who` reads the live board, then the records of each flow (`busfacts.find`). A live record
  gives the branch and the files. The records say if the story is live and in which stage.
- `bus --follow` reads full lines only (`busstore.Tail`). The part of a last line waits for the
  next look, because a writer can append it at that moment.
- `bus say` checks the secrets of the current repository, and of each runner config of the
  flow of the address ("The Agents on the Bus").
- `bus say` posts as the owner. So it refuses with the mark `AUTOPILOT_AGENT`, and when its
  input or its output is no terminal (`buscli.at_terminal`): a tool of an agent has none by
  default. No variable and no option skips this check. A window of Git Bash can have no
  terminal for Python: there, use cmd, PowerShell or Windows Terminal. This is no boundary
  against a hostile agent, because an agent with full rights can write each file of the user.

`doctor` shows the health of the bus in the field `bus` (`busstore.health`). It makes no file and
no folder. Each kind of problem gives one line in `warnings`, and none is a setup item: the
bus never holds new work.

| Key of `bus` | Value |
|---|---|
| `folder` | the bus folder. It can be missing: the first post makes it |
| `write_problem` | why a post would fail, or `null`: a path that is no folder, a folder or a month file with no right to write, or a log that cannot be read |
| `dir_problem` | why the driver does not use `[bus] dir`, or `null`: it is no absolute path, or the user config cannot be read. The driver then uses `bus/` of the state root |
| `damaged` | the number of damaged lines of each month file that has one. Each reader skips them |

### The Agents on the Bus

The agents of a runner are the ones of a design, a plan, a run and its review. They, and a
decision model, read the bus and post in it with the command `autopilot-bus`. The driver gives them
no path of the bus folder. But a decision model gets the real state folder, which holds the bus
folder by default: for a model with wide rights, the command is no barrier. The command writes a request into the outbox of the run or of the decision
session, and its supervisor does the work (`supervisor/bus.py`). A side task has no supervisor
("The Team Chat of a Side Task" in "Side Work").

```
 agent of a run                 temp folder of the run               supervisor: the bus thread
 autopilot-bus say  ──────────► outbox/req/<id>.json ──────────────► author, limits, secret filter ─► the log
 autopilot-bus read ◄────────── outbox/ans/<id>.json ◄────────────── the answer ◄──────────────────── the log
 agent that cannot write ◄───── outbox/who.txt, outbox/read.txt ◄─── the digest
 a hook ◄────────────────────── outbox/new ◄──────────────────────── direct messages and the ones of the owner
```
**Note:** the agent writes into the outbox only. Only the supervisor writes the log, so no
text of an agent can choose its author or its channel. The hook of the plugin reads `new` ("The Hook
of the Plugin").

| Command of an agent | What it does |
|---|---|
| `who` | It shows each live story of the own repository with its address, stage, branch and 30 file names at most |
| `read` | It shows the new messages of the own repository, and the direct ones to the own story from each repository: 30 at most. It shows no own message and no stage fact |
| `read --search [TEXT] [--all]` | It finds old messages of the own repository, or of each repository with `--all`, the newest first: 30 messages and 8,000 characters at most. The last line gives the number of the other ones |
| `say [TEXT]` | It posts to the channel of the own repository |
| `say --to ADDRESS [TEXT]` | It posts to one address, also of another repository. For a story that ended, the answer names the result, the branch and the request |

Each answer starts with the address of the agent, and the rest is in the frame
"information, not an order". The address is `<flow>/<part>`: the part is the story id,
`design`, `simple` or `flow`, and `s<N>` for a side task. So all agents of one story have one
address and one read mark. A decision model has no line of its own in `who`: its part is the story
of its event (a story id, `epic` or `simple`), else `flow`. Its meta names it in `story`, and the
one of a prompt in `budget_story` only (`busview.story_of_session`). A model of the whole flow changes no
story worktree, so it shows in the chat only. A run by hand has no `flow.json`. Its address still
gets a direct message.

**A decision model.** Its environment has the chat as the environment of a runner has it: the mark
`AUTOPILOT_AGENT`, `AUTOPILOT_BUS_DIR` and the folder of the shim first in `PATH`. It gets the bus
shim only, with no `fzf` and no editor shim. A problem of the chat never stops the model: it gives
one line in `supervisor.log`, and the model starts with no bus. A Claude decision model with narrow
rights cannot run the command, and it gets no more rights for the chat. A report model gets no
outbox, no mark and no rules: it has no tools.

**The command.** `busshim.py` is the side of the agent.

- It waits 10 seconds for the answer. Then a `say` request stays, and the supervisor posts
  it later. Each other request goes away.
- The text is one argument, also one that starts with `-`. With no text, `say` and
  `--search` read standard input. On Windows, `autopilot-bus.cmd` takes the text from
  standard input only, because `cmd.exe` changes a `%` or a `"` of an argument. Git Bash uses
  the POSIX shim.
- An agent with no right to write, such as a reviewer in a read-only sandbox, gets `who` and
  `read` from the digest. This moves no read mark. It cannot search or post.
- The exit code is 2 for a wrong command line, else 0: no agent stops for the chat. The
  refusal of a message says to go on with the work.

**The limits.** The supervisor counts them in the log under `bus.lock`, so a restart does not
reset them. Facts do not count.

| Limit | Value |
|---|---|
| Length of one message | 500 characters |
| Messages of one story in one hour, with the direct ones | 20 |
| Direct messages between two stories in one hour, in both directions | 6 |
| Size of one request file | 8 KB |
| Entries of one pass | 50, the oldest first. The supervisor removes the other ones with no read |

A text with a secret is refused, and the answer names the class of the secret only. This
filter also knows the secrets of the runner output ("Secrets in Runner Output").

The secret filter reads the global runner config and each config file of a flow
(`busfacts.config_files`): of the repository, of each story worktree, of the worktree and the
repository of each `worktree` side task, of the folder of each `--dir` side task and of the repository around it, and of each session, also with its `--config-dir`. A message of an agent uses the files of its own flow. A direct
message, a story fact, a live record and the answer for an ended story also use the files of
the flow that they are about. A removed folder gives no file.

**The read mark.** `bus-read-<part>.json` in the flow folder says what the agents of the story
read. `t` is a time: each message before it is read. `ids` holds the read messages from
this time on.

- The command removes the answer file after the print. Only then the supervisor moves the
  mark. So a `read` that ended too early loses no message.
- With a mark, `read` takes the direct messages first, then the oldest ones. The other ones
  stay new.
- With no mark, it takes the direct messages first, then the newest ones. The other ones
  count as read, and a search finds them.
- The mark is not in the state mirror. A lost mark, or one that the driver cannot save, shows
  old messages a second time. A session with no `flow.json` keeps its mark in memory.

**The digest and the file `new`.** The supervisor looks for changes each 5 seconds.

- `who.txt` holds the answer of `who`. `read.txt` holds the last 30 messages that the agent
  can see.
- `new` holds the complete output of a Claude Code `PostToolUse` hook. It has the direct
  messages and the channel messages of the owner that no `read` showed. With no read mark, it has
  only the ones after the start of the story.
- A hook takes the file away. Then its messages count as shown, and `new` does not show them
  again. They stay new for `read`.

**The Hook of the Plugin.** The plugin has a `PostToolUse` hook (`hooks/bus.sh`, then
`scripts/bus_hook.py`). It shows `new` to the agent during a task. The driver adds no hook option
to the ralphex command.

```
new message ─► supervisor ─► outbox/new ─► hook (after a tool call) ─► context of the agent
                                              │
doctor ◄─ state.json ◄─ supervisor ◄─ outbox/hook-claude or hook-codex
```
**Note:** the supervisor writes the message in the form of a hook answer. The hook moves the file,
prints a new answer with the same text and leaves a mark.

- With no `AUTOPILOT_BUS_DIR`, `bus.sh` exits at once. The hook calls no CLI.
- The host is `codex` when the hook input has `turn_id`, else `claude`.
- The hook creates the mark `hook-<host>` with an exclusive create.
- A subagent gets nothing: only its input has `agent_id`.
- The hook renames `new` before it reads it, so a message shows one time. It reads a regular file
  of 64 KB at most, and it follows no link, also not one in place of the outbox or
  of the run folder that holds it.
- The agent can write the outbox. So the hook prints only the text of `additionalContext`, in a new
  answer. Another field of the file, such as `continue`, has no effect.
- A problem of the hook gives no output and exit code 0. It never stops a tool call.
- A side task has no outbox, so it gets no hook message.
- Codex runs the hook only after the `/hooks` trust step, and again after each plugin update.

**The hook marks and `doctor`.** When the supervisor makes the outbox, it sets `hook_marks` of
`state.json` to an empty list. In each pass of the bus thread, also the last one, it adds the host
of each new mark. It never reads the content of a mark. `doctor` shows the field `bus_hook`
(`bushook.py`). It has one proof for `claude` and one for `codex`, from the newest session of all
repositories (by `created` of `session.json`) that says something about this host.

| `state` | Meaning |
|---|---|
| `ran` | The host is in `hook_marks` of the session |
| `no mark` | The host is the executor of a `done` session with `hook_marks`, and it is not in the list |
| `no run` | No session says anything. `session` and `time` are `null` |

- `session` is the id of the session, and `time` is its start.
- A session with no `hook_marks` proves nothing: it is older than the hook, or it had no outbox.
- Each `no mark` gives one line in `warnings` that names the session. The Claude line says to
  install or update the plugin. The Codex line says to update the plugin and to do the `/hooks`
  trust step.
- The line is no setup item: the chat is help only, and `autopilot-bus read` works without the
  hook.
- A `done` run with no tool call has no mark, so it gives a false warning. The next run with a
  tool call removes it.

**The outbox.** The agent controls it, so each entry is untrusted (`outbox.py`).

- The supervisor reads a regular file only. A link, a FIFO, a folder, a larger file and a file
  that is no request give no message. The supervisor removes the entry and writes one line to
  `supervisor.log`. This line holds no name and no text of the entry.
- It writes a new file with an exclusive create, then it renames the file over the target. It
  deletes the entry only, never the target of a link.
- On POSIX, it opens each folder with no link follow and works relative to the descriptor. On
  Windows, it checks each folder before the use. A swap between the check and the use is a known
  limit there.

**A problem of the bus** never stops a run and never changes its result. One thread of the
supervisor does all work of the outbox, so a slow bus holds no other work. Each problem is one
line in `supervisor.log` that starts with `team chat:`. A `say` that the log cannot take now stays
in the outbox, and a later pass tries again. At the end of the run, the supervisor waits 10 seconds
at most for the thread. Then it reads the outbox one last time and removes the folder. This
last pass starts no new request after 10 seconds. No text of a message starts an action of the
driver.

**The rules for an agent.** `busrules.py` holds them as fixed text. No text of a flow, a repository
or a message is in them.

| Session | How its agents get the rules |
|---|---|
| A plan or a design | One line of 500 characters at most in the prompt, before the request for the parts for the owner (`plancmd.with_chat`). On Windows, a prompt of more than 7,500 characters goes with no rules, because `cmd.exe` takes 8,191 characters |
| A new run | The section `## Team chat rules (autopilot)` above the first task of the plan (`layout.ensure_chat_rules`) |
| A `resume`, and a run whose plan has an earlier run that is not `done` | No change: with another plan, the runner cannot continue the old agent session |
| A decision model | The section `## Team chat rules (autopilot)` of its job, after "The Commands". It says that `autopilot-bus` is no driver command (`decidejob.chat_section`) |
| A side task | The same section at the end of its brief, with the full path of its shim in place of the items about `AUTOPILOT_BUS_DIR` (`busrules.side_section`) |
| A plan review or a design review | None: the runner gets a file name only. The command works there too |

## Code Layout

The entry file of the CLI (`common.SCRIPT`, the `.py` file in the `cli/` folder of the
repository) is the entry file only: it puts its folder on
`sys.path` and calls `autopilot_driver.cli.main`. The supervisor, the shims,
the conductor, the watchdog job and the decision-model command line start this
file with `sys.executable` (`common.SCRIPT`), never a package module and never
a launcher.

The launchers `autopilot` (POSIX shell, mode 100755 in the Git index, LF)
and `autopilot.cmd` (Windows, CRLF) are for the user and for the hook text.
Each resolves its own real path through each link, finds Python 3.9 or newer
(`python3`, `python`, and `py -3` on Windows), and runs the entry file by its
real path: `lib/` beside the launcher when that exists (the archive
layout), else the entry file beside it (a checkout). A launcher has no override
variable. With no Python 3.9 or newer it prints an install hint and exits 1.
`common.LAUNCHER` is the launcher of the same layout (`autopilot.cmd` on
Windows, else `autopilot`; `common.launcher_of` finds it from the entry file).
Two constants, two uses:

| Constant | Use |
|---|---|
| `common.SCRIPT` | the `.py` entry file of each process start, with `sys.executable` (or `console_python()`) in the same function |
| `common.LAUNCHER` | text only: `hooks.AP` and the commands that the driver prints for the user. Never in an argument list or a call of `subprocess` |

`tests/test_autopilot_launcher.py` guards this with an explicit list of the
call sites of each constant (module and function). A new use needs a new entry
with its reason.

The driver (`cli/`) and the plugin (`plugin/`) are two folders of one
repository. The driver reads no file of `plugin/`: the decision model, the design
format, the wrapper templates and the version file are in
`cli/autopilot_driver/data/`, and the module `resources` is the one place that
reads them. The plugin reads no file of `cli/` and runs no file of the
checkout: it finds the installed `autopilot` command with one finder script,
`plugin/scripts/find_cli.py`. A skill runs `find_cli.py where` once and then the
printed path. `hooks/hook.sh` runs `find_cli.py run hook <event>`. The finder
reads the range of the CLI versions that the plugin accepts from
`plugin/scripts/cli-versions.json`. A marketplace install takes only `plugin/`, and
this works there: it needs the installed CLI. `where` exits 0 with the path, or 3 (no CLI),
4 (CLI below the range), 5 (CLI above the range) or 6 (no answer to `--version`), and
prints the install, upgrade or update message on stderr. `run` fails open: with no usable
CLI it prints nothing and exits 0. The lookup follows `toolcheck.lookup` and skips each
file of the checkout; a test (`tests/test_plugin_find_cli.py`) checks that the two agree.

```
entry file
  └─► cli
        conductentry
        conductor
        flowresume
        simpleend
        conductsimple
        simpledecide
        conductstory
        conductstart · conductepic
        conductepicend · conductepicpush
        conductepicask
        flowend
        epicdirty
        mergedrequest
        conductend
        epicsync
        termcmd
        setupcli · setupcmd · waitcli · decidecli · termwatch · statustext · buscli
        reportgroup
        wakecmd
        recovertext
        recoverask
        termreport
        reportwork
        report · termhead
        hooks · recover · reportfacts
        recoverchat
        flowwatch
        flowtext
        rebuild
        takeover
        switchreport · flowcmd
        reportmodel
        reportinput
        finalpr
        publishretry
        conductasks · conductover
        conductfix · conductpush
        flowhalt
        changeapply
        changerun
        changeresume
        changecheck
        conductfail · fixtries
        conductstop
        conductgiveup
        conductheal · conductreview
        conductprompt
        sidecli
        promptkind · epicmerge
        supervisor/
        publish · cleanfacts
        flowclean
        cleanup
        acctswitch · decide · removal
        decidelost · placeuse
        decideask · sessionstop · conductanswer
        qnudge · askdeadline · control · qextend
        busside
        busagent
        busview
        termtext
        loginwait
        questions
        waiting
        qcontext
        qshow · qexplain
        delivery · conductrules
        changecli
        answers
        watch · doctor · probe
        quota · watchdog
        reportline
        flowgroup
        idlewake · conductwatch
        wakeplan · agentproc
        quotadisk · grouped · decidetries
        decidelegacy
        reportlaunch
        decideroute · decidecommand · decidebudget
        decidebrief
        runcmd · designstart · designsession
        decidecheck · conductprogress · plancmd · setupwrite
        busfacts
        side
        openmerge · sideplace
        mergefiles · reportgit
        sessions · steps · setupcheck · setupdeps
        sessionlaunch
        routecheck
        probeaccount
        proberesume · routing · tools
        gate · sessioncarry
        configwrite
        configchanges · userconfig · qsource
        capabilities · templates · configvalid · simpleexplain
        epicready
        readiness · conductci · conductpr
        flowreopen
        changes · cicommit · endpass · flowlist
        flowdone · publishrecord
        mirror · cleanwatch
        creation · busshim · busoverlap · busgit
        decidestore · busstore · outbox
        decidejob · publishwrites
        otherflows
        backlog · chataccount · gitlock · events · guard · designmove · conductrec · epicexplain · conductlease · prhost
        simplestory · termlease
        epicstory
        flows
        design
        uncommitted · decidelaunch · limits
        retry
        timing · place · docsconfig · layout · routerlog · classifier · notify · resumematch
        plancheck · toolcheck · ciwait
        cihost · mergeproof
        ini · journal · remotes · updates · wake · worktree · findcli
        sleepguard · templaterecord · watchdogjob · conductlaunch
        jobs · launchlog · configfile
        account · epicstage · flowrules · localpath · bushook
        common
        procinfo · guide · setupmodels
        busrules · gitpath · hostenv · netwait · patterns · readers · resources · retrykeys · updateblock
```
**Note:** each line imports only from the lines below it, so the package
has no import cycles. The shared helpers (`WINDOWS`, `run_quiet`,
`git_root`, `writable`, `pid_alive`, `win_pid_alive`, `kill_tree`) are
called as `common.<name>`, so one test patch reaches every caller.

| Module (in `cli/autopilot_driver/`) | Concern |
|---|---|
| `common.py` | constants, `SCRIPT` and `LAUNCHER` (the entry file and its launcher, see "Code Layout"), JSON files, `log_decision`, the text in one line (`one_line`), processes, Git, state and flow folders, the lock file (`file_lock`); the durable writes (`atomic_write`, `write_json`, `write_text_atomic`, `make_dirs`), the JSON-lines logs (`append_jsonl`; the readers come from `readers`), the hooks of the state mirror, the test-only crash hook (`crash_point`) and the labelled children of `run_quiet` (`CHILD_WATCH`) and `TIMED_OUT`, the text that `run_quiet` returns for a timeout |
| `resources.py` | the data files that the CLI carries in `cli/autopilot_driver/data/` (`DATA`, `read_text`, `asset`, `cli_version`): the decision model, the design format, the wrapper templates and the `VERSION` file. The driver reads no file of `plugin/`; imports nothing from the package |
| `guide.py` | `guide [topic]`: the long texts of the CLI (`TOPICS`: `decision-model` and `design-format`, the data files of `resources`). With no topic it lists them; an unknown topic prints the list on stderr and exits 2. It is the one place that prints a data text for a user or for a plugin document; imports only `resources` |
| `setupmodels.py` | the two model choices of `autopilot setup` (`CHOICES`: `agrouter` and `fixed`; `LABELS` and `NEEDS`, the one source of their text) and the table of the fixed models of `data/fixed-models.json` (`table`, `for_executor`, `belongs`, `split_spec`; `ModelTableError` for a missing file or a model of the wrong family). A model change is a data change; imports only `resources` and `patterns` |
| `gitpath.py` | the Git program that `common.git_root` and `common.git_common_dir` start (`trusted_git`: absolute PATH folders only, none inside the checkout; `checkout_tops`), and the test of a folder that is no link and no junction (`real_folder`, for `removal` and `outbox`); it reads the file system and starts nothing |
| `readers.py` | the tolerant readers of the state files (`read_json`, `read_jsonl`) and the name of the temporary file of `atomic_write` (`temp_path`); `common` keeps their names |
| `mirror.py` | the state mirror in `<git common dir>/autopilot-mirror/`: the copy of each flow and session write (also the subfolders of `NESTED`: `decisions/<id>/`, `changes/<id>/` and `merges/<id>/`, and the numbered files of `NUMBERED`: `plan-explain-<n>.md`, `plan-round-<n>.md`, `draft-explain-<n>.md` and `blocked-<n>.md`), and the restore of lost records; it registers its functions in the hooks of `common`. `restore_record` gives one `decision.json` back while `flow.json` exists (True when the record can be read now; a busy lock raises `LockTimeout`). `restore_lost` gives a flow the parts that it lost alone (its log, `conductor.json`, `side.json` and its sessions), and `restore_session` the lost log and state of one session; it imports `common` and `decidestore`; `cli`, `decidelost`, `flowgroup`, `reportgroup` and `statustext` import it |
| `journal.py` | the step journals of the multi-step operations (`begin`, `Journal.step`, `finish`, `op_lock`, `open_ops`, `crash_points`), the record of a labelled child with no step (`Journal.watched`) and the wait for an orphan child (`wait_orphans`): see Kill Safety |
| `procinfo.py` | the agent host of this process (`detect_host`, from the table of `hostenv`), the start token of a process (`process_token`), which the lock file stores, the command line of a process (`process_command`) and of all processes (`process_list`), a child that outlives a killed parent (`run_child`) |
| `account.py` | the account record (`current`, `label`, `same`, `switched`, `moved`, `key`, `env_for`), the folder of a CLI in a record (`home_folder`), the time of a new login in a Claude folder (`record_login`, `login_time`), the carry mark of a copied conversation file (`record_carried`, `carried_at`) and `account`; imports only `common` and `hostenv`; `limits`, `sessions`, `supervisor/`, `chataccount`, `control`, `acctswitch`, `switchreport`, `hooks`, `quota`, `quotadisk`, `sessioncarry`, `probeaccount`, `wakeplan` and `cli` import it |
| `hostenv.py` | the facts of each agent host in one table (`HOSTS`: the markers, the chat id, the sandbox, the session variables, the `executor` and the `headless` command of a decision model, `headless_of`, the `model_args` and `effort_args` flags of a decision model and `model_args(executor, model, effort)`, which adds only a plain-word value), which `detect_host`, `wake.host_session_id` and `clean_env` read at call time; the clean environment: which variables are session variables of the host (`is_host_var`), `clean_env`, `host_vars_in`, `kept_account_vars`, `login_vars` (`LOGIN_VARS`), `login_marks`, `load_env_file`; the `PATH` of new work without the folders that end with a chat session (`without_session_folders`); the names of the two variables for the agents of a runner (`AGENT_ENV`, `BUS_ENV`) |
| `jobs.py` | the user job that holds the supervisor: the launch methods and their fallback order, the env file, the handle (`poll`, `stop`), `release_job`; the detached start of the watchdog (`spawn_detached`) |
| `sleepguard.py` | the idle-sleep assertion while a run is active (`caffeinate`, `systemd-inhibit`, `SetThreadExecutionState`) |
| `watchdogjob.py` | the start of the watchdog and its user job, behind a fence: `auto_start_allowed` (no job for a state root in a temp folder, with the test-only switch, or on an error), the fence of a watchdog process (`require_run_allowed`), and the only functions that start or end a watchdog, call the job manager for it, or write or remove its job file; the job of each system (launchd, systemd, Task Scheduler), the job record and its repair (`job.json`), the login environment (`env.json`), the call of a session start (`session_start`), `watchdog ensure`, `watchdog stop` |
| `guard.py` | the guard record of a session (`guard.json`: `start` at the session start, `keep` for a check of the watchdog), the run folder and its branch, why the user must look at a folder first (`folder_problem`), the progress mark (`measure`, `advance`), the chain of resumed sessions (`newest`, `resumed_as`), the unread stop request of a session (`stop_request`), the mark of a stop of the owner (`mark_owner_stop`, `owner_stopped`: `owner-stop.json`), the last write of a supervisor (`write_time`, as text `last_write`), the name of the move lock |
| `watchdog.py` | the watchdog: which lost session gets a restart (`decide`: `restart`, `wait`, `skip` or `needs the user`, with a reason), one pass over all sessions (`check`), the pass of an account switch for the live ones (`account_point`), the resume child and its result, the budget, the line for the chat, the calls of the conductor pass, the three wake passes and the look for a later merge (`watch_pass` and `has_work` of `conductwatch`, `wakeplan`, `idlewake`, `reportline` and `cleanwatch`); the process (`run`: the lock, the loop, the idle end), `watchdog status`; a resume that a kill stopped after the `session.json` of its new session and before its supervisor (`half_started`: the old session still has its end state) is restarted to finish it, so the story does not wait for ever |
| `probe.py` | `probe host-lifetime` and its hidden heartbeat process `_probe_beat`; the command line of a pid comes from `procinfo.process_command`; it sends `probe codex-resume` to `proberesume.py` and `probe account-resume` to `probeaccount.py` |
| `proberesume.py` | `probe codex-resume`: the same-session check of a Codex resume through the wrapper; the run of a CLI with a time limit (`run_wrapper`) |
| `probeaccount.py` | `probe account-resume`: the same-session check of a Claude or Codex resume under another account folder, with the carry between the two calls |
| `patterns.py` | regular expressions and fixed texts that read the runner output; the lines of a design session (`DESIGN_REVIEW_LINE_RE`, `DESIGN_FINDINGS_END_RE`, `DESIGN_EPIC_WRITTEN_RE`, `DESIGN_RESULT_RE`, `DESIGN_REVIEW_DONE_RE`, the draft problem lines, `EPIC_PROBLEMS_HEAD`, `START_STORY_Q`, `STOP_HERE`); the limit lines of the runner (`LIMIT_WAIT_RE`, `LIMIT_ERROR_RE`, `TRANSIENT_LIMIT_RE`) and `NO_REVIEW_LINE` |
| `timing.py` | durations, the response-time policy, the limit of active stories (`parse_active`, `max_active`), `policy`, `timer`, `ask-timer` |
| `retry.py` | the retry rule: the limits of `[limits]` in the user and repository autopilot config (the steps, the common keys, `story_decision_starts`, the shipped step values and the ranges), the value and the source of one step and field (`lookup`, `limit`, `story_start_limit`), the bad and unknown keys with one note each in the flow log, and the repository of the limits (`repo_of`); it never raises for a config that it cannot read; the count of the tries in `flows/<flow>/retry.json` (`start`, `failed`, `reopen`, `fatal`, `check`, `succeed`; `tried` and `clear` find and remove the entries of a cause that ended, `drop_subjects` those of stories that start again), the waits with no tries (`wait_for` keeps the first loss, `clear_step` ends the wait) and the problem records in the flow log (`problem`, `solved`, `problems`, `flush`), one note with the time of each try that waits (`failed`, `note_next`); the restart limit of a runner session (`restart_limit`: the number of `--max-restarts` or of an old session, else `<retry_step>_retries`); imports only `ciwait`, `common`, `ini`, `retrykeys` and `timing` |
| `retrykeys.py` | the tables of the retry rule (`[limits]`): the steps, the fields, the defaults, the shipped step values, the ranges, the keys that code reads now (`EFFECTIVE`) and the text of each key (`ABOUT`); `retry` gives each name again; imports nothing from the package |
| `limits.py` | usage-limit reset times (`parse_reset`), the limit view of a session (`limit_view`), and the wait of a session: its length (`session_wait`) and the first loss of its usage limit (`usage_since`), for the supervisor and the watchdog; it imports `account`, `common`, `patterns` and `retry` |
| `resumematch.py` | the ralphex session resume: the runner versions that have it (`session_resume`), the warnings about settings that break it (`setting_warnings`), the notes about model pins (`model_notes`) and the decision lines of a start that cannot resume (`start_decisions`, `executor_change`, `note_rules`); imports only `common`, `ini` and `patterns` |
| `ini.py` | INI files and config paths, the line readers of agrouter (`ini_items`) and ralphex (`ralphex_items`), the runner settings as ralphex reads them (`runner_settings`), all lines of one setting (`setting_spans`), the reader of a tool (`reader`), the test for a file inside a repository (`in_repository`), the removal of secrets from a text (`scrub`), `config-set`, `config-show`, `config-unset` (they replace an autopilot config atomically, and write each other file in place, which keeps its ACL) |
| `templates.py` | config templates and states, the readers of the tool templates (they raise `TemplateError`), the parser of a template (`parse_template`: keys, built-in values, comment text), `config-init`, `install-wrapper` |
| `configfile.py` | the atomic write of a config file of the user (`write_atomic`): it keeps a link, the mode and the ACLs; with `private`, a new or empty file gets mode 0600 and a missing folder mode 0700 |
| `userconfig.py` | lines in a config of the user: the new text (`planned`: from the template, activated in place or inserted) and its write (`apply`), the line to edit (`line_of`) and the editor command |
| `classifier.py` | the classifier of agrouter: the provider and its source, the key state (never a key value), the config lines of a provider and the settings that a repository config must not have (`repo_classifier_keys`) |
| `notify.py` | the notification channels of ralphex: the needed values, the effective values of the global and repository files, the channels that are on (never a value), the settings that stop every run (`stoppers`), and the test message of each channel, with every secret and URL removed from its error; `log_secrets` and `LogFilter` take the notification secrets out of the runner output |
| `toolcheck.py` | the safe check of one tool entry from a repository (`check`): the rules for untrusted text, a lookup that never starts a file of the repository or the current folder, also not through a link (`repo_only`), `starts`, the installed versions and `fits`, the install command of the package manager, and the run of a program with a time limit that ends its whole process tree (`run_bounded`) |
| `tools.py` | the three tool groups of `tools` (`report`): the autopilot tools, the agents with `gh` or `glab`, and the repository list (`read_list`); which tool is needed, the install commands and the logins; every check goes through `toolcheck` |
| `gate.py` | the setup gate: the local items that new work needs (`required_items`: runner, router, Git, Python, an agent CLI, the classifier key, the place of the classifier settings, the repository configs, the notification settings, the required config changes `config:<id>`), each with `item`, `text` and `fix`; it starts no process. The refusal of new work (`require_ready`). The one item of an epic, kept out of `required_items`: `epic_runner` (`epic_items`, from the version record of the runner of this process: a version process starts only when the record is missing), and its refusal (`epic_refusal`, `require_epic`). The items from the results of a caller (`login_items`, `broken_tool_items`, `repo_tool_items`, `host_cli_items`), the readable secret files and the setup case (`setup_case`). When the router is needed (`router_needed`, `routes_through_router`) and which repository configs exist (`repo_config_states`). The settings of one request (`effective_config`, `config_paths`, `flag_value`) |
| `setupdeps.py` | the dependency check of `autopilot setup check` (`check`): the tools, the needed commands of Ralphex (`RALPHEX_REQUIRED`: plan review and session resume; `RALPHEX_ADVICE`: design), the configs, the open items of `gate.required_items` for the chosen model choice, and what each choice lacks. It installs nothing and reads no key (`classifier.state` gives a boolean) |
| `setupcmd.py` | the `setup` command and its parsers (`add_parsers`): `setup check`, `models`, `user`, `repo` and the guide for a terminal (bare `setup`: it needs a terminal on stdin, asks the executor and the model choice, asks before it writes and never asks for a key) |
| `setupwrite.py` | the write of `setup repo` and the file of `setup user`: `write_repo` applies the choice rules (`Refusal` with `models_needed`, `choice_exists` or `executor_exists`) and writes choice 2 (fixed models) into `.ralphex/config` and `.autopilot/config` from the full templates (`templates.write_config_file`; a partial file is merged), and choice 1 (agrouter: the same two files, the wrapper of `templates.install_wrapper_at`, the docs of `docsconfig.with_docs` and `.agrouter/config`, which stays `pending` while agrouter is missing), under one `ini.config_lock` from the first choice check to the model check of the written files, with a comment above each key that setup sets; the runner file is read as ralphex reads it (`key: value`, quotes, `[DEFAULT]`) and a setting is replaced in place; a file whose link leads out of the repository is refused; a retry writes only the wrapper files that are missing; `--replace` changes the choice and rewrites only `REPLACE_KEYS`; `user_state` shows the user config and `--init` writes its template once. Fixed models write no router file, no wrapper and no key; no write holds a key |
| `setupcli.py` | the setup commands and their parsers: `classifier`, `notifications`, `tools`, `setup-check`, `config-changes` |
| `templaterecord.py` | the record `config-templates.json` of the state folder: its read, its change under the lock (`update`) and the cached tool versions; imports only `common` |
| `configchanges.py` | the comparison of the config templates with the record (`detect`), the validity check of the user files at its time, the open changes (`open_changes`) and the answers, and `config-changes` |
| `configvalid.py` | what ralphex, agrouter, the response times and the story limit prove to be not valid: the safe copy of the user files, the load by the tool and the key that its error names, for the files (`check`) or for one new setting (`check_setting`) |
| `configwrite.py` | `config-changes --set`: the rules of a write, the new text of the file, the redacted diff, the check of the new setting and of the notification rows, the write under the config lock and the answer `applied` |
| `setupcheck.py` | the items of `setup-check` (`report`): the commands that a run selects, their start and login in the environment of the launch, the local items of `gate`, the push dry run to the Git remote, the router decision of `--routing` and the repository tools; no command of a repository file and no routing wrapper starts |
| `routecheck.py` | the paid router decision of `setup-check --routing` (`check`): the stop for an unsafe repository config, the temporary config that lets one stage ask, the run of agrouter and the state of its answer; no output of agrouter reaches a text |
| `findcli.py` | the plan runner that a launch selects (`find_cli`), also in a given environment |
| `docsconfig.py` | the routing wrapper and its docs arguments, `set-docs`, `upgrade-wrapper` |
| `updates.py` | tool versions with their cache (`tool_info`), release lookup (runner, router, CLI and plugin), the install way, the plugin update commands, the update options and report of `doctor`, pending and skipped updates |
| `remotes.py` | the remote of a repository: its push URL (`insteadOf`, `pushurl`), the host that selects `gh` or `glab`, the repository URL for `--repo` (SSH aliases resolved), the address that Git connects to (`connect_url`, for a network check), the commit of a branch on the remote (`remote_sha`), the check that only merges of the base came after a commit (`only_base_merges`), the command that reads one pull or merge request (`view_argv`), the ssh that Git uses with a given environment (`ssh_choice`) |
| `capabilities.py` | Claude and Codex status (also in a given environment, with the lookup on its `PATH`), the state of the selected executor for the gate, `setup-check` and the launch (`executor_state`, `command_state`), the Codex sandbox check (`sandbox_modes`, `sandbox_failure`), executor fallback, review support with one Codex state for reviews and one for the work, the version rules of the runner (`runner_has_plan_review`, `runner_has_design` with the pure `design_supported`: True, False or None for an unknown version, which never blocks), the CLIs whose account a session uses (`tools_used`), `catalog` |
| `routing.py` | `route-agent`: the agrouter decision for a subagent, the family mapping, the host default of a repository with no router, `find_program` (agrouter by its path, never by its name), `route_decision` (the route of a decision model start with the full model id: role `decider`, source `agrouter`, `default` or `rule`, and the fail class `timeout`, `error`, `no-decision` or `config`; it takes `DECISION_TYPES` only, never the type `side`) and the `route` decision line (`log_route`, also for a side task); it has no cache |
| `doctor.py` | repository config problems, `doctor` (also `setup_gate` and `setup_case`, and the launch method and sleep guard of active sessions, the watchdog, the `wake` key, the `bus` key and the `bus_hook` key from `bushook`), `config-summary` |
| `bushook.py` | the proof that the chat hook of the plugin runs, from `hook_marks` of each session: the `bus_hook` field of `doctor` and its warnings |
| `plancheck.py` | `check-plan`, `plan-rev` |
| `layout.py` | the docs folders, context files and the plan context line, the two fixed sections of a run plan: the safety rules (`lacks_safety_rules`, `ensure_safety_rules`) and the rules of the team chat (`ensure_chat_rules`), both through `ensure_section`, a runner path relative to the repository (`repo_relative`), `layout` |
| `backlog.py` | backlog item files, the README navigation (`readme_add`, and `drop_lines` for the items that moved out of a checkout), the flow record, the publish commit, `backlog add`, `backlog list` |
| `otherflows.py` | the files that the other open flows of a checkout recorded ("The Files of Another Flow"): `left` gives each file with its flow, and `named` gives them for a log line; imports `backlog`, `common`, `flows`, `gitpath`, `guard`, `layout` and `simplestory`; `designstart`, `runcmd`, `simpledecide` and `supervisor/prompts` import it |
| `design.py` | design (epic) files: steps, `design check` (`check_design`; with `full`, also the parts for the owner: `owner_problems`), dependency waves, ready steps, the steps that need a step (`dependents`), the story table, the open questions of a step, the step description |
| `flows.py` | flow state (`flow.json` under the flow lock), the claim of the conductor (`claim`, which ends each other active claim; `release`), worker leases (`worker_lease`), the flow watcher lease state, step states (`set_step`, with `drop`: the step fields that the same write removes; `SlotsFull` when no slot is free), the limit of active stories of the flow (`max_active`), the plan description of a step, `launch_problem` (a `pending` or stopped flow starts no runner), the accepted epic revision (`blob_hash`, `accept_design`, `design_problem`), `story_label`; the queue records (`flow_questions`) and the order of the queue (`takes_auto`, `queue_of`, `queue_summary`) |
| `chataccount.py` | the account of the chat and the pending switch (`account_switch`): `observe` (one write, only on a change, only for the owner chat), the holder of a session (`holder_of`: its flow, else the first session of its resume chain with `chat-account.json`) and its folder (`folder_of`), the sessions of a resume chain (`chain`), `flows_of_chat` and `chains_of_chat` (the light owner scans of the hooks); the parts of a session that follow the chat (`following`, `follow_list`, `early_follows`) and the account of a resume (`resume_account`); the `switch` decisions (`log_change`, `log_switch`); imports `account`, `common` and `flows`; `acctswitch`, `control`, `flowcmd`, `flowwatch`, `hooks`, `report` and `switchreport` import it |
| `acctswitch.py` | the account switch: `detect` (reads only: the switch, its point and the sessions to move), `switch` (one pass: stop and resume each session on the old account, with the `account-switch` journal and the outcome of each session), and what a pass does with a session now (`open_moves`, `in_move`, `explains_loss`) |
| `switchreport.py` | the `ACCOUNT CHANGED` text: the switch lines that a chat has not seen (`unseen`), their block for `flow next`, the new-login check of its wait (`LoginFile`), and the account switch in one `next` call (`SessionSwitch`, which `cli` gives to `watch.cmd_next`); `watchdog move`; the line of the hooks (`hook_line`), the facts for `flow recover` (`FlowSwitch`) and the switches of the report (`all_switches`) |
| `quota.py` | `quota-probe`: the limit episode, the disk record of the CLI, one cheap `claude -p` call, and the 10-minute cache; imports `account`, `sessions`, `limits`, `patterns`, `hostenv`, `ini`, `common` and `quotadisk`; `cli` and `wakecmd` import it |
| `quotadisk.py` | the `disk-record` step of `quota-probe` (`disk_step`, which skips the older records of a carried file) and the answer helpers of all steps; imports only `account`; `quota`, `wakeplan` and `report` import it |
| `sessioncarry.py` | the carry of the conversation files of the run folders to another account folder: the Claude and Codex selection (`claude_files`, `codex_files`), the copy that never replaces a file (`copy_file`, which writes the carry mark first) and `carry` with its counts; the `resume` step `carry` (`carry_step`: the run folders, the start of the resume chain and the decision lines); the lost line for a runner line that says a session is gone (`log_not_found`); imports `account`, `capabilities`, `common`, `patterns`, `place` and `uncommitted`; `control`, `supervisor/` and `probeaccount` import it |
| `agentproc.py` | what the agent process of a run does (`look`: `works`, `ended` or `silent`; each doubt gives `works`): the process table in one call (`process_table`), the nearest `claude` or `codex` below the runner (`find_agent`), its transcript (`transcript_of`) and the last entry of it (`session_ended`), the processes below it (`descendants`), the pure answer (`judge`); the cheap check with no process (`quiet`) and the last write to a transcript of the run folders (`newest_change`, `run_folders`). It reads only; imports `place`, `procinfo`, `quotadisk` and `sessioncarry`; `supervisor/` imports it |
| `launchlog.py` | the decision log lines of a session launch (`write`): the account, a plan with no review, the decisions of the command, the files that a new worktree moved or kept |
| `sessionlaunch.py` | the start of the supervisor of a session: `launch_supervisor` (under the flow lock it reads the pid of `state.json` again: a supervisor that registered already gets no second one; then the refusals, the opening of an ended flow, the job and the wait for the pid), its environment (`launch_env`), `register_lock`, `launch_lock`, `REGISTER_WAIT_S` and `start_job`; imports `account`, `common`, `flowreopen`, `flows`, `hostenv`, `jobs` and `watchdogjob`; `sessions`, `control`, `sessionstop`, `conductheal`, `decidelegacy`, `acctswitch`, `recover`, `setupcli` and `supervisor/` import it |
| `sessions.py` | `list`, the shims of a runner (`write_shims`, `shim_files`), tool checks, which commands pass the gate (`flow_exists`, `require_setup`), the session launch (`start_session`, `launch_reserved`, `finish_launch`; `sessionlaunch` starts the supervisor), the read of a session state that can be unknown (`read_state`), the test of a state that cannot show which prompt waits (`prompt_unknown`), the PATH rule of a new session (`path_mark`), the runner command of a new session (`new_command`) and of a resumed one (`resumed_command`: the same argv and policy), both through `ralphex_command` (a `decide` session takes `decidelaunch.command`), the executor and command that an argv starts with the configs of now (`runner_of`), the first `state.json` (`plan_file` for a plan review, or `epic_file` for `design-review`); the owner of a flow session |
| `plancmd.py` | `plan` (with `--step`) and `plan-review`; the context block of a plan task (`plan_prompt`); the start of a story plan in this process (`start_plan`, for the conductor: no output, the checks in the order of `plan`; `block` adds the change requests of a simple flow to the text of the runner, and not to the target of the session; `OWNER_PARTS`, the request for the parts that the explanation gives the user, ends this text, and `plan_prompt` does not have it, because `designsession` uses that function too; `with_chat` puts the rules of the team chat before this request) |
| `runcmd.py` | `run`: a run here, a story run (`--step`, the `run-step` journal) and a run in a new worktree (`--new-worktree`, the `new-worktree` journal); the start of a story run in this process (`start_run`, for the conductor: no output, the checks in the order of `run`); the run of a simple flow in this process (`start_simple_run`: the argument tokens of `AP place` go through the real parser, `add_parser`; a refusal is a `FlowError`, and the process gets its folder back after a new worktree); `with_flags` (runner flags that replace the flags of the same name); the flow note of the files that a new worktree took (`log_moves`); `place` |
| `designsession.py` | `design create` and `design review`: the runner design sessions (`--design`, `--design-review`) as sessions of kind `plan` with the mode `design` or `design-review`; their parsers (`add_parsers`) |
| `wake.py` | the wake targets of the owner chat (its terminal tab, its Orca chat: `own_tab`, `own_agent`, `targets_of`), the one delivery of a wake line (`deliver`: typed line, `orca agent send`, notification; `deliver_checked`: the same, and if the delivery is confirmed; `reach_chat`: the first two only), the first target of this terminal (`fallback_target`, for `doctor`), desktop notices (`notify` returns `sent`, `no-tool` or `failed`) |
| `events.py` | model setup and labels, step phrases, the text of each event (a design session: the noun `design`, `design-written`, `design-review-done`), `current_run` (the events of the current supervisor run) |
| `grouped.py` | which events are routine (`routine`, `holds`) and how long `flow next` holds their lines (`HOLD_S`); imports only `events`; `flowwatch`, `watch` and `supervisor/attention` import it |
| `updateblock.py` | the update block of `next` and `flow next` (`block_lines`: a marker line, the progress lines in one fenced `text` block, a marker line; the fence is longer than each run of backticks in the lines; the first marker line is `FLOW_MARK` in a flow, which asks for no text of the chat, else `OPEN_MARK`) and the scanner of fenced code blocks of the Stop hook (`fenced_bodies`); imports nothing from the package; `watch`, `flowtext` and `hooks` import it |
| `watch.py` | reports, events, watch status (the flow lease for a flow session), how the work of a lost session goes on (`after_loss`), `wait`, `next` (a newer watch takes over under `watcher.lock`, which also covers the owner and tab of the session, and the older one reports nothing and moves no cursor), `watch-status`; `claimed` (a queue question holds a session prompt), `answer_lock` and `queue_lock`; the design names in `next` (`design review`, `epic:`, `format problems:`, `DONE · epic file:`) |
| `answers.py` | `answer`, `recommend`, `extend`, `skip-review`, `log`; the one answer rule of these commands and of the question queue (`answer_to`; each command gives its own error texts), what the runner reads for an answer (`to_runner`), `post_answer` (the inbox message of an answer), `prompt_key` (what makes two prompts the same one) |
| `qshow.py` | the plain-text form of a question (`plain_form`), the waiting label, the "Open question" block, the reply reader (`parse_reply`), the notification text; the form prints the context of the question (`context_lines`, `option_lines`, `no_reply_lines`: "The Context of a Question"); a question with `explain` gets the full explanation before its question line, but not in the form after an unclear reply (`full=False`); imports only `common`, `qsource` and `timing` |
| `qsource.py` | the source of a question ("The Explanation of a Question"): the file that it is about (`source_of`: the epic, the plan, or the draft that the user sees), its bytes and blob (`read_source`), the text of its explanation, the fixed line `CHANGED` when the file has other bytes now, or the line `GONE` above the explanation when nobody can read the file (`explanation`), the epic revision that a yes approves (`design_review`), the story of a question (`question_story`) and the error of the queue commands (`QuestionError`); it imports `common`, `design`, `epicexplain` and `flows`; `qshow`, `qexplain`, `questions` and `conductreview` import it |
| `waiting.py` | which claims and sessions wait for the user (`waiting_map`, from the open questions, and the `question wait` leases), the `flow status` view (with the `side` list of the flow); imports `common`, `flows` and `side` |
| `qextend.py` | `extend SESSION`: on a prompt that a queue question holds it moves the timer of that question (`question extend`), else the inbox message of `answers.cmd_extend`; imports `questions` |
| `qnudge.py` | `question shown` with `--notify` and `--nudge`, and the detached nudge process that wakes an idle chat; `unwatched`: on each pass of the conductor, the sweep and the timer of the head of a flow that no chat watches (Story 14); imports `questions` |
| `askdeadline.py` | the end of each question that gets no reply: `expire`, on each pass of the conductor, ends each open question whose time is over, at each position in the queue. `ends_at` gives the time: `answer_wait` after `created`, and the response time after the show for the key `recovery` with no recommendation. A question with a recommendation takes it by `auto`, and each other one is cancelled. `held` names the questions that wait for the owner (the login question, `extend --never`, a question that was added with `never`, a response time `never` of another key): see "The last deadline of a question" in The Retry Limits; it imports `common`, `delivery`, `flows`, `loginwait`, `questions`, `retry` and `watch`; only `conductor` imports it |
| `questions.py` | the question queue of a flow: `question add` (a bound design draft gives its `problems_file` as the details file; the start question and each draft question get their explanation from `qexplain.begin`), `shown`, `answer`, `wait`, `extend`, `list`; the head timer, expiry, prompt binding and stale questions; `rebind` (the open questions of a resumed session move to the new one); `cancel` (with no reason: only the questions that the end of the flow left); each new question gets the field `context` of its caller, else the one of `qcontext.of_question` |
| `qcontext.py` | the context of a question ("The Context of a Question"): what happened, why now, the effect of each option, the effect of no reply and the last error. `DESIGN`, `STORY` and `EPIC` hold the fixed text of each `why` of the conductor, and `of_driver` makes the context from it; `of_decision` (a decision that gave up or is lost), `implement`, `change_text`, `login` and `blocked` are for the other callers, and `of_question` is for a question whose caller gives none; `error_line` cleans the error; imports `common`, `decidebudget`, `decidestore`, `epicstory`, `events`, `flows`, `ini`, `localpath`, `qshow`, `retry` and `simplestory`, and no module of the conductor; `questions`, `conductprompt`, `decideask`, `loginwait`, `recoverask` and `simpledecide` import it |
| `localpath.py` | the paths of this computer in a text for another reader: `private` writes `<local path>` in place of each absolute path, and `local_roots` gives the folders of a flow, also one with a space; imports only `common`; `finalpr` and `qcontext` import it |
| `loginwait.py` | a login that stopped working: the error of the runner (`failed_tool`), the login status (`status`, `renewed`), the one question of a tool and account and its release (`ask`, `release`): see The Expired Login; imports `account`, `qcontext`, `questions`, `sessions` and `tools`; `control` (the stop of a lost session) and `supervisor/` import it |
| `netwait.py` | a lost network: the error of a CLI that names it (`failed_tool`) and the network check (`online`: one TCP connection to the proxy or the host of a URL; `api_url`: the URL of a tool): see The Lost Network; imports nothing from the package; `supervisor/`, `idlewake` and `cicommit` import it |
| `delivery.py` | the delivery of a queue answer through its journal `answer-<qid>.json` (steps `post`, `log`, `accept`, `save`): the stored answer, the checks of each step, `resume_answers` for the sweep; how a session prompt stands (`open_prompt_of`: open, pending or stale), the kept answer and the move of a question to a resumed session; a stopped session keeps its prompt while its flow is held, while the mark `resuming` names it or while a batch of change requests resumes it later |
| `flowwatch.py` | the flow watcher: `flow next` (its lease, cursor, replay, reminders, update lines and their 30-minute hold, story changes, the `◆` lines of the epic gate (`epicstage`, the cursor `epic_stages`), lost sessions and a quiet conductor: its claim `driver` gives the `QUIET WORKER driver` line, and the side tasks: the cursor `side`, an end ends the wait and a start does not); it starts the end pass of a flow whose conductor is given up (`endpass.look`), and it gives the `REPORT` line of an end (`give_line`, `reportline`) |
| `flowlist.py` | `flow list` (`cmd_flow_list`, `flow_list`: the flows of a repository, with the time of the last activity, `flow_activity`); `hooks` uses the two functions too; it imports `common`, `flowdone` and `flows` |
| `endpass.py` | the end of a flow whose conductor the watchdog gave up ("The end pass"): `due` is the test, `go_on` makes one look (`look` is the same for a command, and it never raises): it starts the detached process `flow conduct --by end-pass`, waits for the delay, or runs `last_end` after the last try, with no host call (`clean_up` runs `flow cleanup --no-host` as a subprocess); the tries are the entry `conductor`, `flow`, `end` of `retry`; `begin` writes the field `given_up` of the record in the process of the end pass, so each pass of it does the end only; `take_back` gives the flow back to the conductor of the owner, also while `last_end` stops the sessions: it then ends nothing; `stop_answer` finds a stop answer of the user among the questions of the flow, and `stop_on_answer` stops the flow for it (the record `stopped`, then `flow stop` as a subprocess): then `begin` returns `STOPPED` and `end_here` returns `(STOPPED, why)`; `next_command`, `run_command` (the newest run of a SIMPLE flow, `newest_run`) and `name_action` give the problem of the lost conductor the command after the end; it imports `common`, `conductlaunch`, `conductrec`, `epicstory`, `flowdone`, `flows`, `retry` and `simplestory`; `conductentry`, `conductgiveup`, `simpleend`, `conductwatch`, `flowcmd`, `flowclean`, `flowwatch`, `recovertext`, `reportgroup`, `reportmodel`, `statustext` and `buscli` import it |
| `termlease.py` | the flow watcher lease of a terminal: its owner id `terminal:<pid>` (`owner_id`, `is_terminal`), the comparison of two leases by process and owner (`same_lease`), the test for a lease that another watcher took (`lost`), who holds the lease (`holder`), and the texts for a takeover (`attach_text`, `takeover_text`, `chat_takeover_text`) and for a flow that nobody watches (`go_on_text`); imports only `common` and `flows`; `flowwatch`, `termwatch`, `idlewake`, `wakeplan`, `wakecmd`, `watchdog`, `conductwatch` and `supervisor/` import it |
| `termreport.py` | the final report of a flow as Markdown, a fixed template with no model call, in the layout of "The Final Report" in `report.md`: `render` makes the text from the dict of `report.report_data` and flow.json: the head of `termhead`; the table of the decisions made without the user, each one once, with how to change it (`decision_lines`, `change`); the table of the problems with the tries, the skipped work and the action of each one (`problem_lines`); then the parts of `reportwork`; `render` also puts a given line below the result; it has no part for the sessions and the retry limits, which are in the JSON of `report` only; `CHAT_COMMAND_RE` finds the short command `AP` of the skill, for a text of the terminal; imports `publish`, `reportwork`, `retry`, `termhead`, `termtext` and `timing`; `reportgroup` and `termwatch` import it |
| `reportgroup.py` | the text of the final report as the user gets it, for the command `report` (`add_parser`, `cmd_report`) and for the terminal watcher (`text`): it brings the lost records back, runs `endpass.look` for the named flow only, and makes one report for each flow of the group (`one_report`: a flow whose records cannot make one gives a short line). It adds the stories that are not done of an epic that ended (`unfinished_line`) and writes `autopilot` in place of `AP`; `reports` also gives the end of each flow that the text shows in full, and `cmd_report` saves these ends for the mark of the group; imports `common`, `endpass`, `flowdone`, `flowgroup`, `flows`, `mirror`, `report`, `termreport` and `termtext`; `cli` and `termwatch` import it |
| `flowgroup.py` | the flows that ran in the same time ("The group of a flow" in "The Terminal Flow"), from records only: the run time of each flow of the repository (`spans`, `span`, `still_runs`), the group (`group_of`, `members`), which text the end of a flow names (`is_whole`), and the stories that are not done of an epic that ended (`unfinished`); it starts nothing and imports no part of the report text, so it stays below `watchdog`; imports `common`, `conductrec`, `flowdone`, `flowlist`, `flows`, `idlewake`, `mirror` and `quotadisk`; `reportgroup`, `reportline` and `termwatch` import it |
| `reportline.py` | the line about the final report that the chat gets one time for each end of a flow ("The Report Line"): the test `due`, the write of the result (`settle`), the commands for the report of the flow or of its group and for its mark (`commands`), the line of `flow next` (`text`), and the wake line for a flow that no chat watches: the ends that can still get one (`wake_due`), the write of `pending` (`claim`) and the pass of the watchdog (`watch_pass`, `has_work`); the caller holds `watcher.lock` for `due` and `settle`; imports `common`, `flowdone`, `flowgroup`, `flows`, `gitlock`, `idlewake`, `quotadisk`, `wake` and `wakeplan`; `flowwatch` and `watchdog` import it |
| `reportwork.py` | part 3 of the final report and the parts after it: the goal with the plan file (`goal_line`), what was done, the explanation (`explanation`: the saved text of the report model with a fixed line about its author, its commit and the later commits; nothing with no text), the table of the stories, the task table and the review steps of each story from all its run sessions (`run_blocks`: the newest entry of a task counts, and the models come from `router_log.selections`), the draft state with its reason (`draft_lines`), the conflicts, the CI retries, the CI checks (`check_row`), the side tasks (`side_row`), the runs with no external review, the required items and the clean-up (`cleanup_row`); the starts of the decision models (`decision_model_lines`); the backlog items, with the ones that are in no branch (`backlog_lines`); the open items by fixed rules, with the next steps (`open_lines`, `next_steps`); imports `acctswitch`, `cleanfacts`, `creation`, `decidelaunch`, `flowdone`, `flows`, `reportfacts`, `termhead` and `termtext`; only `termreport` imports it |
| `termhead.py` | the title and the head of the final report (`title`, `head_blocks`): the result with its branch, commits, duration and restarts (`result_line`, `result_word`, `duration`, with the saved end of the flow: `flowdone.ended_at`), one line for each action of the user (`action_lines`), "what is left" (`left_line`), the epic, the final request with its draft state and the last news line of the epic gate (`request_line`, `epic_state`), the worktree (`worktree_line`), the account changes, the limit waits and the number of the decisions; a missing or old record gives a short fixed text; imports `account`, `acctswitch`, `cleanfacts`, `cleanwatch`, `creation`, `epicstage`, `epicstory`, `flowdone`, `flowreopen`, `flows`, `simplestory` and `termtext`; `termreport` and `reportwork` import it |
| `termtext.py` | the safe text of the final report and of the status page: `plain` and `safe` take out each character that can control a terminal, `cell` also escapes the Markdown markup and cuts (with `limit=None` it cuts nothing, for a command, an action, a link or a path), `cut` keeps a link or a path whole in a free text, `where` names the subject of a row, `grid` makes a Markdown table; imports `conductrec`, `epicexplain`, `epicstory` and `simplestory`; `cleanfacts`, `termhead`, `reportwork`, `termreport`, `reportgroup`, `termwatch`, `statustext`, `busview`, `busagent` and `buscli` import it |
| `statustext.py` | the status of one flow as Markdown, with no model and no host call ("The Status of All Stories" in `monitoring.md`): `render` makes the first line, the table of the stories, the side task lines, the diagram and its Note from `flow.json`, `conductor.json`, the whole event log of the plan or run session, the questions and the side record; it writes no record, and `termtext.cell` takes out each control character, cuts and escapes each value; the command `status` (`cmd_status`, `open_flows` and `add_parser`) selects the flows, also those of the mirror; before it reads them, `mirror.restore_lost` brings back from the mirror a lost flow log (first, because each restore writes a line into it), `conductor.json`, side record and session, and `endpass.look` runs for each flow; a lost log or `state.json` of a session and a lost question file come back at their read; one command reads the list of the sessions one time; imports `common`, `conductrec`, `design`, `endpass`, `epicmerge`, `flowlist`, `flows`, `guard`, `mirror`, `publish`, `side`, `simplestory`, `termtext` and `watch`; only `cli` imports it |
| `termwatch.py` | the terminal watcher of a flow (`Watcher`): a poll thread that calls `flowwatch.flow_next` with the lease owner `terminal:<pid>`, a reader thread for the typed lines, and the main loop that prints the questions (`questions.shown` starts the timer), sends each reply to the question that it was typed for, shows the news and ends with the final report; its end at `Ctrl+C`, after a takeover, for a flow that ended and for an epic that ended with a story that is not done (`flowgroup.unfinished`), with the exit code (1 for each `incomplete` flow); the triage of a flow with no kind (`triage_step`, from the triage items of the queue); reads `AUTOPILOT_TERM_POLL_S`; imports `flowcmd`, `flowdone`, `flowgroup`, `flows`, `flowtext`, `flowwatch`, `qshow`, `questions`, `reportgroup`, `termlease`, `termreport` and `termtext` |
| `termcmd.py` | the commands of a terminal: `flow watch` and `flow start` (with `--watch` the start, its header and the watch; else the command of `flowcmd`); imports `flowcmd`, `flows` and `termwatch`; only `cli` imports it |
| `flowtext.py` | the text of a `flow next` report: `flow_text`, the update block (`progress_lines`: the lines that the chat posts as one block, and the lines that the Stop hook checks), the head question with its commands and its form, the lines of a wake-up (`wake_lines`), the story and kind tag of a session (`tag`), and the parts that a terminal shows too: the place of the flow (`place_parts`) and the news (`news_lines`, with the fixed `SIDE` lines); `flowwatch` imports `flow_text`, `progress_lines` and `tag`, `termwatch` the parts for a terminal |
| `recover.py` | `flow recover`: the one action that continues each lost part of a flow (`plan`); it only reads the state (the writes of the command are in `recovertext`); a flow that its conductor owns (`conductrec.owns`) gets no item for its parts, only the items of the chat and one `continue` item for a lost conductor; while the epic gate runs, the text of that item and the reason of a live conductor name the stage (`epicstage.place`: `final checks of the epic: <news line>`); a flow that is due (`flowreopen.due`), also a `done` one, gets one `continue` item for `AP flow conduct` and no item of a part; the chat runs the command of each item, and no chat worker runs a part |
| `cihost.py` | the host interface of the CI wait, the same for GitHub (`gh`) and GitLab (`glab`): `read` gives the state of a request (a closed one has only this, a merged one also its head), its merge state (`merge_state`), its head (`head_of`), its base and one `Check` for each check, with its job, run and one state (`queued`: waits for a runner, `waits`: for something else, `runs`, `passed`, `failed`, `skipped`, `cancelled`, `no-runner`: ended and no runner took it). It reads the jobs of a GitHub run only for a check that is open or cancelled, and it leaves out a cancelled check that a newer run of the same workflow replaced. A GitLab pipeline whose status its jobs do not explain gives one more check with no job, `pipeline`. `read` also gives the flag of a missing approval (`review_missing`). `rules` gives which checks are required (`isRequired`, the branch protection and the rulesets; the merge flags of a GitLab project), the required names with no check yet and if the host accepts a skipped check (None: it does not say yet). A rule that names no check makes each check required, and a required workflow counts by the path of its run. What the host does not say counts as required. `cancel` and `retry` send one request for a job: `accepted`, `temporary` or `refused`. None is a failed read: an error of the tool, or a job of another commit, run, pipeline or project. It keeps no state and stores no text; imports only `common` and `remotes`; `ciwait` and `cicommit` import it |
| `ciwait.py` | the checks of the pull or merge request of a CI wait ("The CI Wait"): when the next read comes (`next_poll`, `poll_due`), the results that permit a merge (`MERGEABLE`) and those that only the user can change (`NO_PROOF`), and the result of one commit: `judge` takes one `cihost.read` with its `rules`, the recorded commit and the limits, and gives the result and the lists of the passed, failed, permitted, skipped, unavailable and unfinished checks; `after_read` puts them and the flag of a missing approval into the CI record of the commit and counts the failed reads in a row; with no network, a failed read is no error; with `strict`, a `none` needs a merge state that is not `unknown`, and with `with_state`, each result that permits the merge needs it; imports only `cihost`; `cicommit`, `conductasks`, `conductci`, `conductend`, `decide`, `decidecheck`, `epicready`, `conductend` and `retry` import it |
| `flowreopen.py` | the one function that opens an ended flow again: `blocker` gives the reason of a refusal and writes nothing (a stopped flow or record, a story that cannot go to `queued`, a dependency that is `failed` or `blocked`, a final request that is merged or cannot be read); `reopen` writes under `flow.lock` and the record lock, in this order: `reopening` and the state `queued` in `flow.json`, no retry entry of these stories and of `epic`, the record (new allowances, fix cycles and CI records, no refusal and no try of the end pass, no question of the end, no mark of a timer and no part that was given up; `running` when it has work; the stage `run` of a new SIMPLE run in `trail`), then `active` in `flow.json`. A kill before the last write leaves the mark, so the next call does each write again; `completed` tells a request with nothing to open. `due` says when `flow conduct` and `flow recover` open the flow first (the mark, or a queued story of a `done` flow or record), and `ended` when a runner launch does (`sessionlaunch.launch_supervisor`: a refusal starts no runner, and a new run of a SIMPLE flow becomes the run of its story, with the plan of that run; `run --new-worktree` asks before it moves the plan); `final_request` reads the final request once and gives the reason that keeps the flow closed; `final_merge` of `flow.json` (`FINAL_MERGE`, saved by `flowclean`) gives the same refusal under the lock, with no read; `drop_mark` ends a reopening that a merged request stops (the record is `done` again, then the mark goes); imports `cicommit`, `cihost`, `cleanwatch`, `common`, `conductrec`, `epicstory`, `flowdone`, `flows`, `layout`, `place`, `retry` and `simplestory` |
| `cicommit.py` | the CI record of one commit (`commits[sha]` of `conductor.json`) and the runner tries of its jobs: `look` makes at most one read of the request when it is due (after a failed read that waits, the record gets the time `next` and the flow log one note), counts the tries, sends the requests that are due and saves the result (`ciwait.after_read`). The start of `ci_wait` and the tries stay after a restart, a new story record, a new request and a forced read; only `reset` starts them again (`new_record` gives that record and writes nothing). A commit with no record takes the start of an older `ci` record, never its result. A job in the queue for `runner_wait` is cancelled, and a job that ended with no runner, or cancelled, starts again after `runner_retry_delay` (step `runner` of `retry`). With no try left, or after a refused request, the check is `unavailable`, with a problem record. The record of a job keeps its name, its result and the times of its tries, also through a reset. Before each request, the record gets an intent, so a kill sends nothing twice. No request goes out after a failed check, after `ci_wait` or in a forced read. `with_state` (the final request): a result that permits the merge is read again while the host does not know the merge state, and each such read counts as a failed one (`reopen`). `fresh` (the last look at the final request): a forced read that gives None with no answer (no network, a failed read or another head); it removes the stored result, keeps the failed reads and the tries, and counts no failure. A merged request counts as `merged` only when its head has the commit (`of_merged`: `prhost.ancestry`, with `prhost.fetch_head` when Git cannot compare), else as `closed` or a failed read. It imports `cihost`, `ciwait`, `common`, `conductrec`, `flows`, `netwait`, `prhost`, `remotes` and `retry`; `conductci`, `decidecheck` and `epicready` import it |
| `recoverchat.py` | the items of `flow recover` that the chat does itself: the account switch, the queue answers and a `flow wake` that a kill stopped, each side task that needs the chat (`side_items`: the action `side` for a result that waits, a `blocked` item for a task with no sign of life), and each lost decision model (`AP resume <session>`, or a `blocked` item when its inbox holds a stop request); only `recover` imports it |
| `recovertext.py` | the `flow recover` command and its text (`recover_text`): the `run here` line of each item; `repaired_plan` calls `decide.repair_flow` and starts the end pass of a flow that is due (`endpass.look`) before the plan, and `recoverask.ask_user` after it, for the command and for `flow wake --fire`; `cli` and `wakecmd` import it |
| `recoverask.py` | the question of each `blocked` item of `flow recover` that needs a step of the user ("The Question of a Blocked Item"): `ask_user` adds it one time under the lock `recover.lock`, with the details `blocked-<n>.md`, and puts its id into the item (`question`); the field `item` of the context finds the question again; the answer `Go on` turns the item into `resume`; imports `common`, `conductrec`, `flows`, `ini`, `qcontext`, `questions`, `simplestory` and `termreport`; only `recovertext` imports it |
| `wakeplan.py` | the wake record of a flow (`wake.json`: `read`, `write`, `pending`, `due`, `take`, `fire`, the margin `MARGIN_S`), the limit episode that a wake-up is for (`episodes`, `episode_for`), the journaled `arm`, the move of a wake-up to a new reset (`put_off`), the limit that `flow next` asks a wake-up for (`to_arm`), and the wake pass of the watchdog (`watch_pass`, `has_work`: arm from an open episode, send, send again, cancel); it never imports `watchdog` |
| `idlewake.py` | the wake-up of an idle flow: the flows with work left (`work_left`, `last_activity`, and `last_work`, which counts no watch), why a flow is busy (`busy`), the record `idle.json`, the mark `woke.json` that it shares with the supervisors (`in_charge`), and the pass of the watchdog (`watch_pass`, `has_work`): see The Idle Wake-up; `watchdog`, `supervisor/attention`, `flowgroup` and `reportline` import it |
| `wakecmd.py` | `flow wake`: the time text of `--at` (`parse_time`), the fire (account check, quota probe, new reset or recover plan) and the output; only `waitcli` imports it |
| `waitcli.py` | the parser of `flow wake`; only `cli` imports it |
| `decidecli.py` | the debug commands of the decision model and their parsers (Story 10): `decide start`, `decide wait` (it ends with each state of `decide.ENDED`) and `decide show`; only `cli` imports it |
| `changecli.py` | the commands of the change requests and their parsers (Story 13): `change add`, `change list` and `change show`; only `show` prints the text; only `cli` imports it |
| `changeapply.py` | the router of the change requests in the conductor (Story 13): `route` is one pass over the open changes, called in the step `stories` before the stages of the stories, once for a stopping flow, at the end rule and at the end of the stop path; a `stopped` flow only ends its batches; it gives true while the model of a batch that has to end may still run; `expand` writes the change ids that each story has to get into `changes` of `conductor.json` (a change for the flow: each story that is not merged); the pure function `target_of` gives the path of one story from the state of the flow, the state and the stage of the story and its newest session (`session_of`): a refusal with a fixed reason class (`flow-stopping`, `story-merged`, `run-finished`), the story text, the plan session, the ready plan, the running run, or a wait that writes no line; `simple_target` does this for the one story of a simple flow (a done flow refuses, and a ready plan or a given plan file waits: `simpledecide` starts that batch); `to_story_text` marks the changes of a story that did not start as applied, with no task (a plan session that the conductor adopts got the old text, so its changes stay open); `revise_draft` answers the open draft of a plan session (`to_plan_session`) or of the design session (`to_design_session`: the changes of the flow, called in the design step) `revise` with the open changes, in place of the queue question, and not for a draft that the user was asked about; the summary and the reason of that answer hold the ids only; `settle` marks a change as applied when the log of the session has the receipt of that answer (`given`), so a kill gives no second answer; `reopen_design` opens the changes of the old design session again after `Start the design again`; `owns` keeps the stages of `conductstory` off a story while a batch of changes is in progress; the paths of a ready plan and of a running run are in `changerun`; it imports `answers`, `changerun`, `changes`, `common`, `conductheal`, `conductprompt`, `conductrec`, `flows`, `guard`, `simplestory`, `uncommitted` and `watch`; `conductor`, `conductstory`, `conductend` and `conductsimple` import it |
| `changerun.py` | the batch of change requests of a running run (`to_run`) or of a plan that is ready (`to_plan_ready`) (Story 13): the one stop after the current task (`stop_run`, found again by `stop_sent` in the state, the inbox and the log of the session) and the wait for it with no model (`wait_stop`; a run that ended first refuses the changes with `run-finished`, a run that failed goes to `conductfail`, a stop of the user ends the batch); then for each change in id order the copy of the plan (`copy_of`: `changes/<id>/<story>.md` in the flow folder), the decision `plan-change` in the worktree of the story (`start`, found again by `find_decision`, after the decision `last` of the record), its question and one follow-up decision with the answer (`asked`), the check of the new plan against the copy (`changecheck.problem_of`), one commit of the plan path only with a fixed message that names the change (`commit`, found again by `made_before`) and the task number from the diff (`changecheck.changed_task`); a decision whose record is lost: `closed` goes on to the check of the plan, and `unrecovered` blocks a story of `steps` (`conductstop.block`; the next pass ends the batch with `abandon`, and the open changes wait for the requeue) or refuses the change of a simple flow with `no-decision`; each refusal after a model start puts the copy back (`refuse`, `restore`: with no copy, the plan of the last commit), and so does a batch that ends with no result (`abandon`; also for a decision that a kill left out of `refs`), but only after its model stopped, and not when a newer run works on the plan (`changeresume.replaced_by`, or `run_started` for a ready plan); a run that somebody resumes or starts in the middle of the revision ends the batch and its decision with no copy put back (`start_over`), and a new batch takes the changes that have no commit; the batch of a simple flow at its implement question makes no commit (`Work.commits`), since that plan is in the checkout of the user, and it ends in the phase `committed`, where `conductsimple` checks the plan; it makes no fetch, pull, rebase or merge; the last step of a stopped run is in `changeresume`; it imports `changecheck`, `changeresume`, `changes`, `common`, `conductanswer`, `conductfail`, `conductheal`, `conductprompt`, `conductrec`, `conductstop`, `control`, `decide`, `decidejob`, `decidelost`, `designmove`, `flows`, `guard`, `simplestory`, `uncommitted`, `watch`, `watchdog` and `worktree`; `changeapply` imports it, `simpledecide` for the decision of a revision (`find_decision`, `start`) and the batch at the implement question (`begin`, `run_started`), and `conductsimple` for its end (`release`) |
| `changeresume.py` | the end of the batch of a stopped run (Story 13): `resume_run` handles the phases `committed` and `resuming`; a newer run (`replaced_by`: a resume, or a new run of the story by `AP run --step`) means that the run goes on already, and an open journal of a resume (`half_resumed`) is finished with the same session; `changed_inputs` compares the plan and the folder of the stopped session with the story, its flags with the newest run of the story, and its executor and command with the configs of now; `start` calls `control.resume_session` once and keeps the folder of the conductor process; `applied` writes the last line of each change with its task; `refuse` gives the changes of a run that stays stopped the class `uncommitted` or `resume-failed` (the plan keeps the commit, and the story gets the `run-stopped` question); `release` ends the batch; `user_stopped` finds a later stop of the user in the log of the session: then nothing resumes the run; `end_decisions` stops the model and cancels the open questions of a batch that ends early (also those of a decision that took the place of a lost one); a busy lock waits for the next pass; it makes no commit, fetch, pull, rebase or merge; it imports `changecheck`, `changes`, `common`, `conductfail`, `conductheal`, `conductprompt`, `conductrec`, `control`, `decide`, `flows`, `guard`, `journal`, `questions`, `resumematch`, `sessions`, `simplestory` and `uncommitted`; `changerun`, `simpledecide` and `simpleend` import it |
| `changecheck.py` | the checks of a plan that a decision model revised for a change request (Story 13): `problem_of` compares the new plan with the copy of the old one (`no-edit`, `lost-work`, `plan-check`), with the current and the older box rules; a box that the model checks needs a new `Skipped:` note in the same task (`checked`, `notes`, `added`); `changed_task` gives the number of the first task that the diff changes; `safe_reason` and `may_hold_secret` keep a text that can hold a secret out of the flow log; it imports `decidecheck`, `decidejob`, `ini`, `plancheck` and `uncommitted`; `changerun` and `changeresume` import it |
| `changes.py` | the change requests of a flow (Story 13): the append-only record `changes.jsonl` (in the state mirror), the ids `c<N>` under `changes.lock`, the checks before a write (`check_text`: empty, too long, a NUL character or a secret; `known_story`; `refusal`: `story-merged` or `flow-stopping`), the new line of a change (`mark`), a refusal with its full reason in the flow log (`refuse`, one entry of the kind `change`), the update lines of `flow next` (`update_lines`: fixed text, ids, the task number and the reason class; the cursor is the count `changes` of the flow's `seen.json`), the views folded from the lines (`views`, `view`, `brief` with no text, `pending`, `missed`: a change that a done run does not have), the fixed reason classes (`REASONS`) and the line "Changes asked by the user" (`block`: at most `BLOCK_CHARS` characters, or the `limit` of a caller such as `decidebrief`, each change cut to its share with `cut`; `fitting` gives the changes that need no cut) in the feedback of a draft, in the job of a question prompt and in the text of a new story plan (`story_block`: each change that the story applied; `plancmd.start_plan` adds it to the text of the runner, not to the target of the session; `take_open` first marks the open changes as applied when no conductor is at work); each change of a simple flow is for its one story (`simplestory.SIMPLE_ID`), and its lines say `flow`; it imports `common`, `conductrec`, `decidejob`, `flowdone`, `flows`, `ini` and `simplestory` |
| `sidecli.py` | the commands of the side work and their parsers (Story 3): `side start`, `show`, `done`, `list` and `clean` (`clean` calls `cleanup.clean_side`); each prints one JSON line through `flows.run_flow_command`, and only `show` prints text of the user. The brief comes from `--brief-file`, never from the command line. The group has a `description` and no `help`, so the top help stays the same. `done` calls `busfacts.refresh` first, so an overlap message comes before the end fact. Only `cli` imports it |
| `side.py` | the side record (Story 3): `flows/<flow>/side.json` (a task holds fixed fields only, `edit` holds `side.lock`, `common.on_missing` when `flow.json` is missing, mirrored) and the folders `side/<id>/` with `brief.md` and `result.txt`. `start` checks the flow, the options and the brief (`check_brief`), writes the task as `starting`, with `places.lock` from the check of the place to this record, makes the work place (`sideplace`) and flips it to `running` (`common.crash_point('side.placed')` between the two, outside the rollback). Then it routes the stored brief (`routing.route_agent` with the type `side`, never under `side.lock`) and stores the fixed `route` words with a second `edit`; a kill during the call leaves a `running` task with no route (Story 4). After the route, it writes the command of the team chat into `side/<id>/bin/` and adds the chat rules to `brief.md`. `refresh` moves a `running` task with a settled result file (`QUIET_S`) to `ended`; `show` (`SHOW_CHARS`, the secret scan), `done` (`--result-file`, the checkout warning), `list_tasks`, `stale` (`STALE_S`), `seen_state` (a pure read: `ended` for a `running` task with a settled result file), `news` (the ids that `flow next` reports, from the cursor `side`), `mark_stopped` (`flow stop`) and `update_task`. It never deletes `side.json` or `side/<id>/`. It imports `busrules`, `busshim`, `gitlock` and `routing`; `busfacts`, `busside`, `busview`, `cleanup`, `placeuse`, `flowcmd`, `sidecli`, `waiting`, `flowwatch`, `recoverchat` and `report` import it, so it never imports them |
| `openmerge.py` | an open merge in a worktree of a flow (Story 4 of the retry epic): the one place that aborts a merge that can hold work. `kind_of` names it (`base`, `story` or `other`); `settle_epic` (the integration worktree, before a story merge) and `settle_worktree` (a story worktree) apply the rules of "An open merge": `settle_worktree` gives the conflict of a merge that stays before a publish, or (before a new plan) saves and aborts each merge; `base_first` says that the merge of the base goes before each story merge (the cycle `merge-conflict` of the epic is open, or a base merge is open and that cycle can start), and `MergeWaits` refuses the story merge then; `save_and_abort` saves the staged content, the modes, the deletions and the open conflict files in `flows/<flow>/merges/<owner>-<start>-<merge head>/`, verifies the copy and only then runs `git merge --abort` (`SaveFailed`: a problem names the files, and the merge stays open); `epic_work` and `story_work` put the newest save back before a fix attempt and tell what the event text must name; `put_saved` does the same for the merge that `epicsync` opened; it imports `common`, `conductrec`, `epicstory`, `flows`, `gitlock`, `mergefiles`, `retry` and `steps`; `epicmerge`, `epicsync`, `conductpush`, `conductend`, `conductepic`, `conductprogress` and `conductstart` import it |
| `mergefiles.py` | the files of an open merge as Git and the worktree have them (Story 4 of the retry epic): `read` gives the record and the copy of each path that `openmerge` saves (the staged content, the mode, a deletion, an open or resolved conflict, the text of an edited file, and a file of `git add -N` as a file that is not staged), `merge_head` the commit of the open merge, `conflicts` and `staged` the entries of the index, `in_the_way` the untracked files that an abort would delete; only `remove` changes a file; it imports `common`, `flows` and `steps`; only `openmerge` imports it |
| `sideplace.py` | the work place of a side task (Story 3): `protected` and `check_dir` (`--dir`), `check_repo` (`--repo`), `work_folders` (the worktrees that both refuse: `worktrees_of` a flow that is not `done`, `left_worktrees` of a `done` one), `resolve_base`, `target_of` (the branch of the base, for the merge proof) and `make_worktree` (the sibling `<repo>-side-<id>` on the branch `side/<flow>-<id>`). It starts only `git` and makes no network call. `side` imports it |
| `hooks.py` | the Stop hook, `hook` (runs and flows that need a chat, the account of the chat and its change) |
| `worktree.py` | changed files, snapshots, the commit of a checkout (`head_commit`), flow baselines (`flow.json` first), restores |
| `place.py` | branch names, the default branch, worktree paths and setup, the place of a run (`implementation_place`), the move of files to a new worktree, the files that the driver copies into each worktree (`is_config`) |
| `creation.py` | the creation records of a flow ("The Creation Records"): `Record` (`adding` around `git worktree add`, `found` for a reuse, `settle`, `cleaned` for the results of the clean-up), `owner_mark`, `push` and `on_remote` (the branch on the remote), `on_borrowed_branch`, `has_moved` (a takeover took the folder), `made_parts` (what the flow made and nobody removed), `save` (the write of a caller that holds `flow.lock`: `Record.held`), and the draft `made-intent.json` of `flow rebuild` (`read_draft`, `adopt`, `drop_draft`). `steps`, `designstart`, `epicmerge`, `sideplace`, `publish`, `runcmd`, `rebuild`, `placeuse`, `removal`, `cleanup`, `cleanwatch`, `flowclean` and the supervisor import it |
| `uncommitted.py` | the plan a run ticks, the tasks with all boxes ticked but no commit, and the `resume` refusal text (`exact resume lost:`) |
| `decide.py` | the decision model of a flow event (Story 10): the start (`start`: the record `decisions/<id>/decision.json` with an id under a lock, the secret check, `job.md`, the folder of the event `folder_of`, the command of `decidecommand`, the launch of a reserved session id; `new_start` routes each start through `decideroute.route_start`, and `first_start` saves `event.txt`), the step of a decision (`advance`: running, lost with the `AP resume` fix, or the strict read of `result.json` and the check of the outcome by `decidecheck`; a failed check settles `gave-up` with its reason class; one check each `ciwait.POLL_S` while the CI of a fix runs), the retries with the same job bytes after `decision_retry_delay` (`decidetries`; the state `waiting` until then; none when the commit of the fix is there: `conductprogress.fix_commit`, class `committed`), the budget of the story (`decidebudget`), the repair of a job of 2.2.1 (`legacy_due`, `legacy_repair`, `repair_flow` for `flow recover`, `counted_starts`), and the one driver question of a decision that gave up (`decideask`; none for a fix that the real state refutes, and none for a `review-choice` decision while no start is left for its story: the conductor answers that prompt itself; the question has a timer (`Stop the story`, which blocks that story only) for a story of `steps`, and none (kind `question`, free text) for a decision of no story, of the SIMPLE story or of the epic: `decidebudget.timed`); no launch and no question for a quiet flow; a decision whose record is lost (`decidelost`): `advance` reads the pointer `replaced.json` first, follows `replaced` to the new decision, and gives `closed` or `unrecovered` as the end (`ENDED`: the states of a view that moves no more; an end has no outcome); a decision of the story `epic` (`epicstory`: the final pull request of an epic) runs in the epic worktree (`folder_of`) and counts as one more story for the budget |
| `decidestore.py` | the record of a decision (Story 10): its ref (`parse_ref`), its folder, `decision.json` (`read_record`, `save`), its lock and its log lines; `DecisionError` for a wrong call. `read_safe` is the read of a past decision: it raises nothing and gives the record or the reason class (`missing`, `damaged`: no JSON or no valid record (`valid`: the known fields, each start with its session or its problem, `folder` and `command` after a launch, and the subject keys of the event, each subject value a text and `session` an id), `denied`: an access error). `save` writes `starts.json` before the record (`read_starts`: the flow, the story, the subject session, the grant and the number of the starts, which never goes down). It keeps the story of the subject session, because that session can be gone when the record is lost. `read_job` gives the parts of `job.md` of a decision, and `save_pointer` writes `replaced.json`. `next_id` gives the ID of a new decision, above each ID in the decisions folder and in the flow log. `ENDED` names the states of a view that is over (`settled`, `closed`, `unrecovered`); it imports `common`, `decidejob` and `decidelaunch`; `control`, `decide`, `decideask`, `decidebudget`, `decidelost`, `decidetries` and `mirror` import it |
| `decidelost.py` | a past decision whose record cannot be read: `failed_read` counts one try of the retry rule (step `record`, cause = the decision id, the id of a try is `read-<n>`; nothing during `record_retry_delay` and nothing with no try left) with one note in the flow log, and gives the view `unreadable` (`view`: the keys of a decision view with the unknown values empty, and in `session` the newest session of the decision that can still run). With no try left, and for a missing or damaged record only, it asks the state mirror for this record (`mirror.restore_record`); it gives None when the record is back, and `decide.advance` then reads it again. `readable` removes the tries after a read that works. The caller of `unreadable` waits, and the other stories go on. With no valid copy, `recover` replaces the decision one time, under its lock. It writes the pointer `replaced.json` (`pending`), stops the old models (`end_models`), cancels their questions, reads the real state (`decidecheck.over`) and the inbox (`answer_waits`), and starts one new decision with the field `recovery` from `job.md` or from the open prompt of the caller (the review findings come from the plan session: `decidejob.read_findings`). After a kill, `adopted` finds that decision again, and one with no start gets its start. `left_grant` gives the new decision the accepted retry of the lost one. `finished` says if the old model came to its end: half of a plan edit is no done work. The ends with no new decision are `closed` (nothing is missing) and `unrecovered` (one problem with the action of the owner). A stop or a lookup that is not possible has its own tries (cause `<id>:stop`, `<id>:lookup`). `keep_abandoned` remembers in the pointer that nobody needs the result. For a caller of `unrecovered` with no story to block, `ask` adds one driver question and keeps its qid in the pointer (`question`), so each later view has it as `driver_question`; `asked` gives the view with that question, or None while the caller waits; `old_ended` stops an old model that still runs, before a new one starts. `stop_answer` and `asked` skip a superseded question (`conductrec.superseded`), and `stopped` also reads `halt.models` of `flow stop`. `current` and `read_current` give a caller the decision that counts for a ref; `facts_of` and `event_of` give the event and the subject of a decision, also while its record cannot be read; it imports `common`, `conductanswer`, `conductrec`, `control`, `decideask`, `decidebudget`, `decidecheck`, `decidecommand`, `decidejob`, `decidelaunch`, `decidestore`, `decidetries`, `flows`, `guard`, `mirror`, `retry`, `sessionstop` and `watch`; `decide` imports it and gives it `decide.start`, and `changerun`, `conductfix`, `conductprompt` and `conductstop` import it for the end `unrecovered` |
| `decideask.py` | the questions of a decision: `drop_questions` cancels the open questions of its model, `ask` adds the one driver question of a decision that gave up (`question_text`: fixed text with ids; the sender `DRIVER`, the `OPTIONS`), and `drop_lost` cancels both kinds for a decision whose record is lost (`questions_of` finds them). `recovery_end` gives the end of a decision that replaced a lost one and gave up (`unrecovered`, or `closed` when nobody needs it): it gets no driver question, and `ask` writes the problem of the lost decision. `add_lost` adds the driver question of a lost decision for `decidelost.ask` (fixed text with ids). `option` gives the recommended option: the stop of a story of `steps`, else a new try while a decision start is left. `used` says that a timer took this option before for the event and the subject: then no question comes, and the caller ends the part. `flow_quiet` says that a flow starts no model now, and `flow_held` that the owner holds it: a decision then stays open. `followed` gives the decisions that the conductor follows, and `reask` asks their superseded questions again with a new id, for `flow resume`. It imports `conductrec`, `decidebudget`, `decidecheck`, `decidejob`, `decidelaunch`, `decidestore`, `decidetries`, `epicstory`, `flows`, `qcontext`, `questions` and `simplestory`; `decide` and `decidelost` import it |
| `sessionstop.py` | the stop of an old session that must run no more, also after a kill of its supervisor: `stop` gives `ended`, `registering` (a supervisor can still register: try again) or `stopped`, and it raises an error of `FAILED` while a runner can live (`refuse_orphan`, `refuse_live_child`, and `refuse_unknown` for a state that nobody knows: the process list decides); a report model is found and stopped by the identifier in its command line (`end_report`), and with no `session.json` its supervisor is found by `_supervise` and the session folder, and no saved pid gets a signal (`stop_unnamed`); `may_hold` says that a session state can still hold a runner; it imports `common`, `control`, `decidelaunch`, `flows`, `guard`, `procinfo` and `sessions`; `conductgiveup`, `conductheal`, `decidelost`, `placeuse` and `reportmodel` import it |
| `decidetries.py` | the starts of one decision in the retry rule (step `decision` of `retry`): the subject of its entry and problem (`subject_of`: a story id, `epic`, `design` or `flow`; the cause is the decision id, the id of a try is the session), `retries` and `wait` (`decision_retries`, `decision_wait`), `count`, `next_start` (`spent`, `waiting` or `ready`; a start that the 2.2.1 repair replaced counts nothing and has no delay), the `decision` problem of a decision with no start left or with a failure that no new start can change (`record`; none for a stopped session or a quiet flow) and `solved` when a later decision of the same event and subject succeeds (`solve`), the one problem of a decision whose record is lost (`lost`: solved at once for the end `closed`, else open with the action of the owner), the problem of a decision folder with no access (`no_access`, and `access` when it is back); `problem_id` is the id of that problem; it writes the tries and the problems through `retry` only; `save_head` is the step `decision-head` of the resume journal (the branch tip becomes the new `head` of a start with a recorded end); it imports `common`, `conductprogress`, `decidebudget`, `decidejob`, `decidelaunch`, `decidelegacy`, `decidestore`, `flows`, `guard` and `retry`; `resumed` says that an `AP resume` took the place of an ended start; `due` says that a `waiting` decision starts its model at the next `advance`; `decide`, `decideask`, `decidelost`, `conductfail`, `conductfix`, `control` and `fixtries` import it |
| `decidebudget.py` | the decision starts of a story (Story 14): `story_of` (the `story` of a decision record, else the story of the session of its subject, `simplestory.story_of`, else None: the decisions of no story, such as the design stage and the flow, are one more group), `story_starts` (the starts of one story, of every decision; the flow loads once), `starts_of` (the story and the starts of one decision: the larger number of its record and of its `starts.json`, and with neither file the number of its sessions (`model_sessions`) that resume no other one: `kept_starts`), `launch_story` (the story that the meta of a model session keeps as `budget_story`), `limit` (`story_decision_starts` of `[limits]`, 40), `starts_left` (below that limit) and `has_start` (the same for one record, or a start of its grant), `granted` (the starts that the grant of a decision adds: `story_starts` does not count them), `kept_grant` (the grant of a decision, also from `starts.json`), `grant_used` (a decision of the flow holds the grant of a question), `session_story` (the story of one session of the flow) and `session_has_start` (`starts_left` for that story: the conductor asks it before it starts a decision for a prompt); an old record with no `story` key counts with no migration; it reads the records and writes nothing; `timed` (the story of the record is a story of `steps`: the timer of the driver question of its decision blocks that story only; for a decision of no story, of the SIMPLE story or of the epic, the timer takes a new try) and `BLOCKS_ONLY`, the last sentence of that reason; `no_option` adds `NO_REPLY` to the reason of a question with no recommended option (what the driver does with no reply); it imports `decidecheck`, `decidelaunch`, `decidestore`, `flows`, `retry` and `simplestory`; `decide`, `decideask`, `decidelost`, `decidetries`, `conductanswer`, `conductprompt`, `conductstop`, `conductfail`, `simpledecide` and `fixtries` import it |
| `decidecheck.py` | the checks of a decision outcome against the real state (Story 10): one check for each pair of the event table (`CHECKS`; `check` gives `(ok, reason class)`, a pair that the event does not allow is not ok; `ci-failed` also reads the published commit and the request in one read of `flow.json` before the lookup, and puts them into the record: `sha`, `checked_pr`; a story with no request is in a publish, so its checks are `pending`): `answered` closes the prompt of the subject session, which did not fail; `fixed` reads the epic (`design check`), a newer run session of the story (`simplestory.of_story`), the checks of the pull request (`checks_pass`: the CI record of the published commit after at most one read, `cicommit.look`; a story with a merge conflict reads them strict: a `none` needs a merge state that is not `unknown`; `time_left` is what is left of `ci_wait` for this commit), the published resolution of a conflict (`resolved`, with the facts of the first start that `conflict_facts` gives; an old record with no facts uses `conflict_sha` and the epic head of now), and a changed plan that `check-plan` takes (`file_sha` at the first start); `asked` needs an open question of the flow with a recommendation, newer than the start. It reads the state only; for the story `epic` (`epicstory`), `ci-failed` reads the checks of the final request, strict, for the head of `epic/<slug>`, and `merge-conflict` reads the epic worktree (`epicstory.fixed`). For a decision whose record is lost, `over` says whether its work is done already (`done`, `open`, `gone` or `lookup`), and `at_start` gives the facts of the start that it compares |
| `decidecommand.py` | the command of a decision model start (Story 10): `command_for` gives the argv with the program of a clean `PATH` (`find_program`), the rights of a ralphex agent (`claude_rights`, or the Codex sandbox) and the flags of the route, or the reason class `no-cli` or `sandbox`; `executor_of` is the executor of the next start; `folder_of` is the folder that the model runs in (`in_folder` changes to it); `decide` and `decidelost` import it |
| `decidelegacy.py` | the job file of a decision that 2.2.1 started ("A job of 2.2.1"): `stale` (the 2.2.1 form, and a file that it names is gone; only the text of the driver counts, never the event text), `replaceable` (the last start is over and left no result), `rewrite_job` (the same event as a job of the CLI, with the review findings of a findings question), `no_restart` (why the watchdog starts no lost decision model again) and `resume_refusal` (no `AP resume` with a stale job); `control`, `decide`, `decidetries` and `watchdog` import it |
| `decidelaunch.py` | the launch rules of a session of kind `decide` (Story 10): its command at a start and at a resume (`command`: from `extra['command']`, else the argv of `restore_from`, never a ralphex runner), its extra (`prepare`: no `command`, no `step`, `wake` `off`), the resume checks that it skips (`resume_skips`), the pointer `replaced.json` of a decision whose record was lost (`pointer`; `inactive`: its record counts no more), the sessions that no resume starts (`resume_refusal`: the pointer says that another decision counts, a newer start replaced it, its decision ended or its record is gone, or an old model question is open), the error line of a failed launch (`error_of`), and the meta of the orphan check (`orphan_view`: the job file is the target). The kind `report` follows the same launch rules (`is_model` is true for both kinds, `is_report` for this one), but nobody resumes it (`ONE_START`) |
| `decidejob.py` | the decision model (Story 10): the strict read of `result.json` (`read_result`) and the hash check of `job.md` (`same_job`), where a lost file comes back from the state mirror first, the event kinds with their subject keys, outcomes and commands (`EVENTS`, with the route type of each event in `Event.route`), the text of `job.md` (`build_job`: the section "The Decision Model" and, for a design event, "The Design Format" (`resources.read_text`; `JobError` `no-skill` when a data file is missing), the bounded event text, all findings of a plan review (`findings_section`: never cut; `JobError` `findings` when they are not available or over `FINDINGS_LIMIT`), the rules of the user, the commands with the full `question add` form of `question_line` and the decision key `QUESTION_KEY`, the result contract), the read of such a job (`parse_job`: the event, the ids, "The State at the Start" and the event text), the findings of a findings question from its prompt (`findings_of`) or from the state of its plan session (`read_findings`, for a recovery and a job of 2.2.1), the job of a record with its secret check (`safe_job`, `secret_in`, `known_secrets`), the strict reader of `result.json` (`parse_result`, `ResultError` with a fixed reason class; `read_plain` reads the file, and `outbox` uses it too) and the fixed prompt of the command (`prompt_for`); the job has the rules of the team chat too (`chat_section`, from `busrules`) |
| `busstore.py` | the store of the message bus, the one writer of the bus folder: `bus/` of the state root, or `[bus] dir` of the user config (`folder`). `post` appends one message to the file of the month (`YYYY-MM.jsonl`) under `bus.lock`, and a `key` that this month or the month before holds posts nothing. Its `check` gets the messages of these two months under the same lock and can refuse the post. `secret_class` is the secret filter: it refuses a message (`SecretRefused`), and in a fact, an overlap message or a live record it writes `[hidden]`. `safe_names` does this for a list of file names that goes into a text. `read` gives all messages and the number of damaged lines of each file, and `Tail` gives the new messages at each call. The live board has one record for each live story (`write_live`, `remove_live`, `live`). `pair_marks` holds `overlap.json`, the marks of `busoverlap`, under `overlap.lock`. `health` gives the folder, a write problem, a bad `dir` value and the damaged lines, and it creates nothing. The files have mode 0600; imports `common`, `configfile`, `decidejob` and `ini` |
| `busoverlap.py` | the overlap messages of the message bus: `counted` leaves out the files of the plans folder, and `tell` compares the files of two live stories and posts one message of the kind `overlap` to each of them (author `driver`). The text names first the story that got a common file first; with equal times, the one that started first, then the address. A new common file gives one more message, at most one in an hour (`QUIET_S`). The mark of a pair is in `overlap.json` of the bus folder (`busstore.pair_marks`), and the next overlap message of any pair removes the marks of a story that has no live record. A caller handles the OSError of the bus; imports `busstore` and `common`; `busfacts` imports it |
| `busgit.py` | the Git reads of the message bus: `changed` gives the files of a work place that differ from its base, with the untracked ones, `own_files` the files of its own commits, and `read` is one Git read. No read takes the index lock of the folder, and a failed read gives None; imports `common`, `place` and `worktree`; `busfacts` imports it |
| `busfacts.py` | the facts of the driver on the message bus ("The Message Bus"): `sync` compares `flow.json`, `conductor.json` and `side.json` with `bus.json` of the flow, posts the start, each stage and the end of each story through `busstore.post`, and keeps the live record of each live story. A side task is the story `s<N>`, with no stage fact. `result_of` says how a story ended (None: it is live), `config_files` gives the runner config files that can name a secret of a flow, `stories` reads the records, `find` gives one story of them, `side_place` the repository and channel of a side task, `target_channel` the channel of a direct message to an address, `ending` says how a story ended with its branch and request, and `owed` gives the facts that the log does not have. After the posts, `sync` compares the files that it read with the other live records of the repository, and `busoverlap.tell` posts the overlap messages. `refresh` is a `sync`, then a new read and compare of the files of one live story: the supervisor calls it while a session works. `after` calls `sync` for the flows of a command (its `--flow`, or the flow of its session). `sync`, `refresh` and `after` raise nothing and print nothing on stdout; imports `busgit`, `busoverlap`, `busstore`, `common`, `conductrec`, `epicstory`, `flowdone`, `flows`, `gate`, `gitpath`, `guard`, `layout`, `place`, `side`, `simplestory` and `worktree`; `busagent`, `buscli`, `busside`, `busview`, `cli`, `conductor`, `sidecli` and `supervisor/progress.py` import it |
| `busview.py` | what the owner and an agent both see of the message bus: the fixed frame (`framed`), one message as one safe line (`line`), the search (`matches`), the live stories (`stories`) and the check of an address (`target`). Each value goes through `termtext.plain`. It also gives the story and the part of a session (`story_of_session`, `part_of`). A run with no `flow.json` has an address too: its sessions give its parts and its repository. It changes no flow, posts nothing and never starts the end pass; imports `busfacts`, `busstore`, `common`, `conductrec`, `decidelaunch`, `epicstory`, `events`, `flows`, `guard`, `side`, `simplestory` and `termtext`; `buscli`, `busagent`, `supervisor/bus.py` and `supervisor/progress.py` import it |
| `buscli.py` | the command of the owner for the message bus ("The Message Bus"): `bus` prints the messages of the filters and follows the log, `bus who` prints the live stories, and `bus say` posts to a channel or to one address. `bus say` refuses with the mark of an agent and with no terminal (`at_terminal`). A read calls `busfacts.sync` for each flow of a live record; `bus who` and `bus say --to` call `endpass.look` first. The command has a `description` and no `help`, so the top help stays the same; imports `busfacts`, `busstore`, `busview`, `common`, `endpass`, `flows`, `hostenv` and `termtext`; only `cli` imports it |
| `busagent.py` | one agent on the message bus ("The Agents on the Bus"): its address, channel and read mark (`Agent`), the answers of `read`, `search`, `who` and `say`, the limits, the digest and the text of the file `new` (`hook`). `read` gives the next mark, and the caller saves it (`save`). It never calls `endpass.look`; imports `busfacts`, `busstore`, `busview`, `common`, `flows`, `notify` and `termtext`; `busside` and `supervisor/bus.py` import it |
| `outbox.py` | the outbox of a run, on the side of the supervisor (`Outbox`): the folders, the read of untrusted requests (`requests`), the answers (`answer`, `has_answer`) and the files `who.txt`, `read.txt` and `new` (`write`, `has`, `remove`); the form of a request (`request`, `new_id`); imports `common`, `decidejob` and `gitpath`; `busshim`, `busside` and `supervisor/bus.py` import it |
| `busside.py` | the command `autopilot-bus` of a side task, which has no supervisor: it reads the state root, the flow and the task from the task folder of the shim, calls `busfacts.refresh` before `read` and `say`, and uses `busagent.Agent` with the address `<flow>/s<N>` and the repository and channel of `busfacts.side_place`. It saves the read mark after the print. A refused write gives the read-only text, each other bus problem the text that the chat is not available. `main` also passes the command of a run agent to `busshim.main`; imports `busagent`, `busfacts`, `busshim`, `common`, `flows`, `outbox` and `side`; only `control` imports it |
| `busshim.py` | the command `autopilot-bus` on the side of the agent: the text of the shim files (`shims`, `file_names`, `write`), the command line (`parse`), the request, the wait for the answer and the digest of an agent that cannot write. The shim of a side task has the same file names and gives `SIDE` to `_shim`; imports `common` and `outbox`; `busside`, `sessions`, `side`, `supervisor/bus.py` and `supervisor/survive.py` import it |
| `busrules.py` | the rules of the team chat for an agent, fixed text only: one line for a prompt (`PROMPT`), a section for a plan and for the job of a decision model (`HEADING`, `RULES`), and the section of a side task with the full path of its command (`side_section`). The items are `COMMON` and then the items about the path; imports no module of the package; `decidejob`, `layout`, `plancmd` and `side` import it |
| `decidebrief.py` | the brief that routes the start of a decision model (Story 9): `compose` gives the text and its sha, in the same blocks for every event (the event kind and ids, the event text cut to `EVENT_CHARS`, the story section of the epic or the flow task (for a simple flow with the title of its plan), the stage and step of the conductor, what is done with the done and open tasks of the story plan, and the change requests of the user, newest first, at most `CHANGES_CHARS`), at most `TOTAL_CHARS` characters in all; the story section comes from `flows.step_description`, and its secret check reads the source lines (`story_lines`, from `flows.step_text` and `design.step_raw`), else from the saved copy of the accepted epic (`designstart.ACCEPTED`), else it is a fixed line; the text holds no time and no random value; a secret raises `BriefError` with the class `secret`; it reads only; it imports `changes`, `common`, `conductrec`, `decidejob`, `design`, `designstart`, `epicstory`, `flows`, `plancheck` and `simplestory` |
| `decideroute.py` | the route of each decision model start (Story 9), asked by `decide.new_start` only: `route_start` composes the brief (`decidebrief`), writes `brief.md` and `event.txt` (`save_event`) beside `job.md`, reuses the route of an earlier start of the same decision that agrouter decided for the same `job_sha` and `brief_sha` (`reusable`), else asks `routing.route_decision`; a repository with no router gets source `config` (the model of `[decision]`, `config_route`) or `rule` (the host default) with no brief and no call; a secret in the brief or a failed call gives source `default` and a fail class; `start_fields` is the part of the start record, `announce` sends the one fixed `⚠` line through `wake.deliver` and writes one `note` of the flow log for a failed route; `start_rows` lists the routed starts of a flow for the report (a launched start of an older record with no route is a `default` row); `route_report` and `note_report` route a report model; it imports `common`, `decidebrief`, `decidejob`, `routing`, `setupmodels`, `timing` and `wake` |
| `readiness.py` | the draft reasons of a pull request (`draft_reasons`): the open boxes, the work without a commit, the changed files and the review phase of a run; `branch_tip` |
| `publish.py` | push the run branch, open its pull or merge request; a story publish into `epic/<slug>` with the recorded base; the publish journal (`PUBLISH_STEPS`); what an ended publish of a done run gave, from the log of its session (`ended_publish`: only a publish with a request is in `flow.json`); a run with no story starts the clean-up of the flow first (`flowclean.tidy`) |
| `publishrecord.py` | the records of the publish of a SIMPLE flow in `flow.json`: the branch of a request before its create (`intend_simple`), the request with an empty `proof` (`record_simple`; `draft` and `ready` for a wanted draft, `stayed_draft` for a reused draft that no publish wanted, which `finalpr.clear` removes), the proof of the request (`prove_simple`, through `prhost.proof`) and why the run has no request (`no_request`, `record_no_request`) |
| `prhost.py` | the requests on the host (`gh` or `glab`): the lookup of the open request (`open_pr_of`: found, none or `PrLookupError`), open and reuse; the guarded create of the final request (`final_request`, see Kill Safety) with the second look up after a create with no URL (`open_pr`); the change of the draft state (`mark_ready`, `set_draft`), the read of one request with its text (`request_at`) and the write of its text through the API of the host (`set_text`); the proof of the final request from one read of it (`proof`: open or merged, into the recorded base, with the checked head and each story merge); the read of the recorded request of merged work as a merge proof (`merged_request`: merged into the recorded base, the recorded URL, the repository of the remote and no fork); the record of each request in `requests[<branch>]` of `flow.json` (`remember`: `url`, `number`, `branch`, `base`); the read of the request that a publish has to respect (`find`: the recorded one, else an open one, else the newest closed or merged one since the flow started); the read of the newest merged request into the base that opened after the recorded one (`newer_merged`, only for a final request that lacks a part); the rules of a publish for this request (`existing_pr`: with no commit only an open one counts; the conductor and each publish of a final request open no new one after a closed one or a merged one without its commit; `final` also blocks one merged into another base and gives the step of the owner on the host); the errors that can end with time (`temporary`, `error_line`, which also removes each secret with `ini.scrub`); the error of a host or a tool with no draft requests (`no_drafts`), which `create_pr` and `set_draft` keep in their reason; `create_pr` with `normal` then opens a normal request |
| `gitlock.py` | the Git locks of a flow: `git.lock` (the story steps and the launch of a story run) and the publish lock of each story (a publish and `design merge`); the one lock of the work places of all flows (`places_lock`); both with `flow.lock`, for the clean-up of a whole flow (`clean_locks`); the stop checks under `git.lock` (`require_launch`, `idle_git_lock`) |
| `steps.py` | stories in Git: `design worktree` (the `design-worktree` journal), `publish_epic` (the final pull request, for `design publish` of `flowcmd`; it ends only a flow with no open conductor record, and `close=False` ends none: the gate of `conductepic` does it after its last look; `draft=True` opens or keeps a draft while a problem of the flow is open); the Git helpers of the epic branch, which `designstart` and `epicmerge` use; the changes that are not committed (`dirty_files`, `refuse_dirty`, `HeldWorktree`); the owner check after a takeover (`owner_problem`, part of `require_epic`) |
| `designstart.py` | `design start`: the integration branch and its worktree, the move of the flow changes to it, the restore of the source checkout (the `design-start` journal); `finished`: the epic of flow.json has the path and no `design-start` journal is open |
| `cleanup.py` | the clean-up of one piece of merged work: a story (`clean_story`, after `design merge`) and a `done` side task (`remove_side`, `clean_side`). It names the targets of the proof (`side_targets`) and records the end; `removal` does the work. `release_story` and `release_side` end a finished session before a Git lock. `flowclean`, `epicmerge` and `sidecli` import it |
| `cleanwatch.py` | the look for a merge of the final request after the end of the flow ("The Later Merge"): the record `cleanup` of `flow.json` (`begin` in the write of `done`, `settle` after each clean-up, `drop` for a flow that another one took over, `pending`), its times (`next_read`, `is_late`, with the limits of the step `final_check`) and `is_due`; the pass of the watchdog (`watch_pass`, `has_work`), which saves the next read (`take`) and then runs `AP flow cleanup` as a child (`clean_child`); and `recorded_final`, the final request as `flow.json` records it. It imports `common`, `creation`, `flows`, `hostenv`, `retry` and `watchdogjob`; `flowdone`, `flowreopen`, `flowresume`, `flowclean` and `watchdog` import it |
| `cleanfacts.py` | the clean-up in the final report ("The Clean-up in the Report"), from saved records only: `pieces` (each branch with its worktree, from the creation records and `unrecorded`), `rows` (the field `cleanup`), `problems` (the rows of the class `cleanup`; `needs_owner` says which work gets one), the fixed text of each reason code (`REASONS`) and the step of the owner (`step_text`: `STEPS`, `REQUEUE` and `PUBLISH`, with the commands of `words`). It imports `backlog`, `cleanwatch`, `creation`, `endpass`, `flowclean`, `flowreopen`, `flows`, `guard`, `removal`, `retry`, `side` and `termtext`; `reportfacts`, `reportwork` and `termhead` import it |
| `flowclean.py` | the clean-up of a whole flow ("The Clean-up of a Whole Flow"): it first saves the commit count of the report (`reportgit.save`: `clean` before a removal, `tidy` also for a held flow); `clean` (the read of the final request in `read_final`, the list of the work in `works`, the rule of what stays in `kept_by`, the refusals of the flow in `refusal`, one removal under `gitlock.clean_locks` in `attempt`, the marks and the reasons in `save`, which also says if a later clean-up can remove more: `can_go`), which never raises for a refusal; `tidy` is the clean-up that the driver starts itself: it never raises, and `leave_folder` first takes the process out of a folder that can go; `clean_flow` is `flow cleanup`. It imports `cleanup`, `cleanwatch`, `conductrec`, `creation`, `endpass`, `epicstory`, `flowreopen`, `flows`, `gitlock`, `layout`, `placeuse`, `prhost`, `remotes`, `removal`, `reportgit`, `side` and `steps`; `publish`, `epicdirty`, `flowend`, `conductepic`, `flowcmd`, `cleanfacts` and `cli` import it |
| `removal.py` | the removal of a merged worktree, its remote branch and its local branch (`remove_work`, `Removal`): the reads and the proofs, the last look under `places.lock`, the three removals and the saved results. It holds the reason codes, the checks of a folder (`folder_blockers`) and the test-only points `CLEANUP_POINTS`; `cleanup` imports it |
| `mergeproof.py` | the proof that one exact commit is merged (`prove`: `ancestor`, `request` or `patch`), the targets as the host has them (`targets`, `host_tip`) and `Unread` for what nobody can read now; it imports `common` and `remotes`; `removal` imports it |
| `placeuse.py` | who uses the folder of a worktree ("The Users of a Folder"): the records of all flows and side tasks (`claims`), the sessions that work there (`workers`, `busy`, `sessions_in`) and the end of an own finished session (`end_finished`); `removal` and `cleanup` import it |
| `epicmerge.py` | `design merge`: the journaled merge of a published story into `epic/<slug>` (`MERGE_STEPS`; `no_request`: a publish with no request tool needs no request here, but the conductor asks for its proof first; `check_run` takes a story that is blocked with `no_proof` only with the checked commit of the conductor; `take_remote`: a fast-forward to the integration branch on the remote first; `require_no_newer`: a manual merge also reads the story branch on the remote and refuses newer commits, "The End Stages"), the story table and the backlog items built from `HEAD`, and the completion of the unfinished merges of other stories (only the commit of their journal: a newer published commit is a refusal, and `expect` and `expect_pr` of the conductor refuse a commit or a request with no checks: `CommitChanged`; an open merge in the integration worktree goes to `openmerge.settle_epic` first, and a conflict is saved before its abort) |
| `mergedrequest.py` | the final request that the host says is merged ("A merged final request"): `take` runs `look` (`prhost.find` on `requests[<epic branch>]`, then `check`; when a part is missing, `prhost.newer_merged` and `check` of this request; `check` runs `prhost.fetch_head`, then it finds each missing part: the base, the `merged_sha` of each `done` story, the history of each backlog file, the design move, and later work through `prhost.proof`) and `accept` for a complete request (a merged verdict of `cicommit.look` with `force`, then the request, the publish fields and an empty `epic.proof` in one write under `git_lock`); `prove` saves the proof at an end with no result, and `report` writes the one problem of a missing part and solves the one of an older merged request; a failed read is the answer `why`, which the retry rule of the caller counts; it imports `backlog`, `cicommit`, `common`, `conductpush`, `designmove`, `epicready`, `epicstory`, `flowdone`, `flows`, `gitlock`, `prhost`, `publishretry`, `remotes`, `retry` and `steps`; `epicdirty` and `conductepic` import it |
| `epicsync.py` | the base branch into `epic/<slug>` (Story 14): `sync(flow, info)` runs under the Git lock of the flow, in the epic worktree. It fetches the base from the remote of the epic; when the base is already in the branch (`merge-base --is-ancestor`) the result is `current`, else it merges the commit of the base with a normal merge commit (`merge --no-ff`, no rebase) and pushes with `steps.push_branch` (a normal push, never forced): `merged`. A conflict stays open in the epic worktree and gives `conflict` with the unmerged files, and nothing is pushed; an open merge of the base gives `conflict` again with no new merge, because a decision works on it. Another open merge is saved and aborted first, and a new conflict gets the saved work of an earlier merge of the base back (`openmerge`). A branch that a kill left ahead of its remote is pushed (`current`, `pushed`). A remote epic branch that is ahead (a user updated the request on the host) is taken first as a fast-forward (`take_epic`), so the push is not refused for it. A dirty worktree with no open merge, or one where `git status` fails, is refused (`steps.HeldWorktree`); the files of the runner (`worktree.without_runner`) and the untracked copies of the repository configs (`steps.untracked_configs`) are no change. A lost network is `offline` (`conductpush.offline`), no failure. `base_merges` counts the merges of the base at the top of the first-parent chain of the branch, down to the first other commit or to `epic.base_since`, and `take_base=False` keeps the base out and only pushes. `take_push` takes a push of the user under the same lock: it fetches the commit, saves and aborts an open merge (`openmerge`) and makes a fast-forward; a refusal is a `FlowError`, and False says that the network is off. Git and the remote are the state, so a rerun after a kill merges once and pushes once (the test-only crash points `EPIC_SYNC_POINTS`: `epic-sync.merged`, `epic-sync.pushed`). The result has `result`, `merged`, `pushed`, `files` and `head`, the epic commit that the checks of the final request must belong to; it imports `common`, `conductpush`, `epicstory`, `flows`, `gitlock`, `openmerge`, `prhost`, `remotes` and `steps` |
| `epicready.py` | is the final pull request of an epic ready to merge (Story 14): `read(flow, url, folder, sha, ci)` makes at most one read of the request (`cicommit.look` with `strict` and `with_state`, with the CI record of the head `sha`) and gives the verdict `{kind, why, ci, entry}`. `ready`: the request is open, the host says `clean` and the result of the head permits the merge, or the request is merged. `conflict`: the host says it conflicts with the base, also with no checks. `failed`: the checks failed. `wait` (no failure, no question): running checks, a merge state that is still `unknown` (the next read comes `host_retry_delay` later and counts as a failed one), a new head or an older commit on the host (a field `ci` of another head is dropped for a new one, `conductci.renew`), a lost network. `user`: `ciwait.NO_PROOF` (`closed`, `unavailable`, `unfinished`, `skip-refused`, `unknown`), also with no `gh` or `glab`. The caller keeps the `ci` of the verdict; `entry` is the CI record of the commit. No name of a check and no output of the tool is in `why`; `sync_due` says when the base is due again; it imports `cicommit`, `ciwait`, `conductci` and `epicstory`; `prove(info, url, sha)` reads the request one more time before the end of the flow and gives `ready`, `wait` or `user` with the proof (`prhost.proof`); `last_read` gives the verdict of one new read (`fresh`) for a head that is `ready`: no answer is `wait` with `no-answer` |
| `epicstory.py` | the virtual story `epic` (Story 14): the final pull request of an epic as the subject of the fix cycle. Its id `EPIC_ID` is in the `stories` of `conductor.json` (`conductrec.story` gives it the stage `ended`) and never in the `steps` of `flow.json`. The helpers: `is_epic`, `worktree_of`, `pr_of`, `head_of` (the commit of `epic/<slug>` in the epic worktree), `not_pushed` (the remote does not have the commit of a CI fix: `checks`, or `lookup`), `step_of` (the epic in the form of a step: the worktree, the request, and the head as `published_sha`), `pushed_head` (the head of that branch on the remote), `ahead` (has a branch on the remote a commit that the epic branch does not have; None with no answer), `new_push` and `push_ends_conflict` (did the user push a commit to the epic branch, and does it end the conflict with the base), `subject` and `facts` (the subject of a decision and the ids of its event text), `words` (the words for a text of the user) and `fixed` (the check of a `merge-conflict` fix: no open merge, the base on the remote is in the branch, the remote has the commit of the local branch; a lost network is `lookup`), `epic_has` (does the branch have a commit), `conflict_solved` and `keep_conflict` (is the last conflict resolved, also after the clean-up removed the branch). `decide.folder_of`, `decideask`, `decidecheck`, `conductfix`, `conductasks`, `decidebrief`, `conductrec`, `flowclean`, `reportfacts` and `simplestory.name_of` use it; it imports `common`, `flows` and `remotes` |
| `epicstage.py` | the news lines of the epic gate (Story 14, Part B): the stage `final checks` of the final pull request. `write` puts a note into the flow log with fixed text, the key `epic_stage` (`LINES`: `final-checks`, `base-merged`, `conflict-fixed`, `checks-fixed`, `ready`, `waiting`, `report`) and an optional `epic_ref` (a decision or a commit); a line with the id and the ref of the last line is not written again, and `ever` writes the start line once for the flow. `entries` and `last` read the lines. `line` is the `◆` update line of `flow next`, `view` the `epic_stage` of `flow status` (`stage`, `news`, `ready`, `reason`, `since`), `place` the words of `flow recover` (`final checks of the epic: <line>`; none for a `done` flow). A text and a reason hold fixed words and ids only. `conductepic`, `conductepicend` and `reportmodel` write the lines; `flowwatch`, `flowcmd`, `recover` and `termhead` read them; it imports only `common` |
| `rebuild.py` | `flow rebuild`: the restore from the mirror, else a COMPLEX flow written again from its epic and story branches, also as the takeover of the integration branch of an old flow ("Take Over an Epic": `first_own_commit`, the transfer under the locks), with its conductor record and the start of the conductor |
| `takeover.py` | the read-only rules of a takeover for `rebuild.py`: the old flow (`taken_by`, `check_owner`), the base and the final request (`base_and_request`) |
| `flowdone.py` | the end of a flow: the state `done` (`close`, `close_epic`, `close_run`; `live_sessions` keep a flow open) with its `result` (`complete`, or `incomplete` while a problem is open: `open_problems` gives these problems, and `finalpr` writes them into the final request; `opened_draft` writes the field `final` for a draft that the publish opened; the publish of a done SIMPLE run solves the problems of its story, except the class `CHANGE`; `about_request` finds a problem with the final request itself, which says nothing about the work), the question that opens it again (`reopen`), the end of each story with no merge (`block_open` blocks each story with work left in one write, while the caller still wants this end; `write_story` records the problem of a `failed` or `blocked` story, with the cause of `cause_of`; `write_stories` records each story that got none), the record of the conductor of a done flow (`end_record`), the test of a finished flow (`flow_finished`; a merge conflict that a conductor still handles is work left: `conflicted`, `conflict_open`), the test of a final pull request that has the last merge (`epic_published`: its time and `published_all`, which `design publish` writes under `git_lock`: every story was done; `published_waiting` lists the stories a draft waited for, and a draft is the end while none of them is done), `conducted` (the flow has a conductor record that did not end: `close_epic` then leaves an open flow open), `keep_open` (the flow is `reopened` before the epic publish of the gate, and in a publish by hand with a conductor record), `done_by_hand` (the end of `flow done`, whose command is in `flowcmd`), and `mark-reported` (`mark_group` marks the flows of a group report, which `save_shown` saved), with the parsers of the two. `close` also writes the record of a later merge (`cleanwatch.begin`), and `reopen` removes it. The saved end of a flow (`ended_at`), its name (`end_key`) and the record that owes the chat the report line of this end (`owe_line`, "The Report Line") are here too |
| `designmove.py` | the move of a finished epic to `docs/designs/completed/` in `design publish` (`complete`): its links, its commit and its path in `flow.json`; the undo of a move that a kill stopped (`take_back`, from the record of `publishwrites`) |
| `publishwrites.py` | the record of a publish write in the epic worktree (`epic.writes` of `flow.json`): `record` and `clear`, the backlog write of `design publish` in one commit (`land`), and `finish`, which completes a backlog write or takes a design move back after a kill, when each recorded file and index entry is a recorded state or HEAD; an item becomes `merged` only when the README links its file; it imports `backlog`, `common`, `designmove`, `flows`, `layout` and `worktree`; `steps`, `epicmerge` and `epicdirty` import it |
| `conductrec.py` | the conductor record of a flow (Story 4, `conductor.json`: `pid`, `token`, `state`, `stage`, `step`, `design_session`, `superseded`, `handled`, `check`, `review_qid`, `ask`, `stories`, `trail`, `epic`, `changes`, `commits`, `taken`, `given_up`, `stop_reason`, `restarts`, `restart_mark`, `refused`): `read`, the change under its lock (`edit`, `update`), `add_trail` (the next stage of a story in `trail`: `edit` calls it in the same write), `obsolete` and `superseded` (the questions whose answers a resume makes count no more), the story record of the story stages (`story`, `update_story`, `stage_progress` for new entries of `progress`; a simple flow has the one id `simple`, its own stages `explain`, `decide` and `publish` and its own fields `title`, `goal`, `places`, `place`, `explain`, `question`, `revisions`, `revise` and `published`), the progress of the change requests of a story (`change`, `update_change`, Story 13), the CI record of a commit (`commit`, `update_commit`), the mark of an option that a timer took (`subject_of`, `decision_key`, `is_taken`, `answered`, `note_answer`), what an answer to a question of the flow says (`by_of`: `user`, `agent`, `auto` for the timer or None; `summary_of`; `STOPS` and `is_stop`; `user_stops`: the user gave a stop word), the live test of the conductor (`alive`: the pid and its start token), the work test (`pending`: an active flow with work, `simplestory.has_work`, and a record that is not `done`, `stopped` or `refused`), the restart test of the watchdog (`restart_due`: `pending`, a dead conductor and no live holder of `conductor.lock`, `locked`) and the restart budget (`count_restart`: `conductor_retries` starts in a row that change no step field of the record give `refused`, after the problem of the class `conductor`; `solve_restarts` solves it when the record is final and not `refused`: the end pass keeps it open); the owner test of the claim readers (`owns`: a record that is not `done` or `stopped`, also `refused`: `flow recover` gives no item for a part of the flow, only one `continue` item for a lost conductor); it imports only `common`, `epicstory`, `flows`, `retry` and `simplestory` |
| `simplestory.py` | the virtual story of a SIMPLE flow (Story 15): its fixed id `SIMPLE_ID` (`simple`) in the `stories` of `conductor.json` (the `steps` of `flow.json` stay empty), `is_simple`, the work rule of a flow for the conductor record (`has_work`: an active flow; a complex one that is not finished; a simple one also with a `publish` in `flow.json`, so a kill before its close is still work), why a flow needs no conductor by its kind or its state (`idle_reason`) and the note text of each kind (`DRIVER_RUNS`); the story helpers that also work with no `steps`: `step_of` (the step of a story, or `view`: the flow in the form of a step), `worktree_of` (the worktree of a story, or the one of the run, else the flow repository), `of_story` (a session of the story: its `step`, or no step), `story_of` (the story of a session), `story_ids` (the stories of a flow: the one id, or the ids of `steps`) and `plan_path` (the plan file now: the run worktree, its `completed/`, the repository, its `completed/`); `given_plan` (the file of `flow start --plan`, until `Plan again` replaced it); the words of the virtual story: `name_of` (`the flow` in place of `story <id>` in a log line) and `ask_text` (the fixed text of each driver question, ids only); it reads the story record as saved (`saved_story`), since `conductrec` imports it; it imports only `common`, `epicstory`, `flows`, `layout` and `uncommitted`; `conductrec`, `conductor`, `flowcmd`, `decide`, `decidecheck`, `decidebrief`, `conductfail`, `conductheal`, `conductprompt`, `conductstory`, `conductsimple`, `simpledecide`, `simpleexplain`, `changes`, `changeapply`, `changerun` and `changeresume` import it |
| `flowrules.py` | the rules of the user (open question 21): an entry of the flow decision log with `by user` and the text `rule: skip-review`, `rule: skip-plan-review` (each with `on` or `off`) or `rule: reviewer claude\|codex`; the newest entry of a name wins, and an unknown name or argument is no rule (`parse`, `rules`, `skip_review`, `skip_plan_review`, `reviewer`); `review_limit`, `rule_skips_review` and `review_dropped` say when a run does not wait for the Codex limit of its external review, for `supervisor/limits.py` and `watchdog`; imports `common` and `patterns` |
| `conductrules.py` | the answers of the rules of `flowrules` to the plan review prompts: `review_answer` gives the answer of a plan review pick or findings question of a story plan from the rules, only with an offered option, else None; `no_start_answer` gives the answer of the same two prompts when no decision start is left for the story (the findings question `All findings`, the reviewer pick its default), only with an offered option, else None; it imports `answers`, `flowrules` and `patterns` |
| `conductlease.py` | the claim and the leases of the conductor (Story 11, moved out of `conductor.py`): one `Leases` object holds the claim of the label `driver` (`claim`, `release`), its lease (`hold`: `flows.worker_lease`) and the `worker.json` watch lease of each watched session (a set: `watch`, `unwatch`, `watch_set`, `end_all`; the design stage calls `watch_set` with its newest session, as a resumed design session replaces the old one; `hold` holds the claim lease once, and again after `release`); a watch lease changes only when its `pid` is the own pid, and a session with no folder gets no lease; it imports `common` and `flows` |
| `epicexplain.py` | the explanation of an epic for the design-review question (Story 4, open question 18): `write_explain` writes `<flow folder>/epic-explain.md` with no model start, with each part of the epic for the owner in full (`part_lines`: the goal, the non-goals, today, the target architecture, the risks and owner actions; `story_lines`: what a story changes, why, what the owner sees, when it is done; `order_lines`: the waves and an ASCII graph with its **Note:**; `table_part`: the open questions with their defaults, and the decisions made without the user); a missing part gives a fixed line, and an empty cell reads `not given`; `change_lines` compares the epic with `epic-seen.md`, the copy that the owner saw last, by heading, by story id and by task id; `ini.scrub` takes each secret out of the text; `design_question` gives the arguments of the design-review question (`--approve-design`, `--decision design`, recommend yes; `questions.add` writes the explanation); `conductpr`, `simpleexplain`, `qsource` and `qexplain` use its parts (`first_sentences` of a section, `part_lines` with other patterns, `moved`, `change_lines`, `kept_text`, `logged_choices` of the decision logs, `choice_rows`, `cell`, `count`, `link`); it imports only `design`, `plancheck`, `ini`, `common` and `flows` |
| `simpleexplain.py` | the texts of a SIMPLE flow for the user (Story 15, open question 30), with no model: `write_explain` writes `<flow folder>/plan-explain-<n>.md` for round `n` (one more for each `Revise the plan`; `explain_path` gives its path) with each part of the plan for the owner in full (`part_lines`: the Overview, the Context and the Post-Completion; `more_parts`: each other `##` part of `OWNER_RE`, such as Risks, and a link to each part that is not in the text; `task_lines`: each task with its files and steps; `check_lines`: the validation commands and the test steps; `file_rows`: the files of each `**Files:**` block and of `Files involved`; `run_lines`: the place of the run with the publish sentence; `decision_rows`: the decisions made without the user, from the flow log and the logs of the plan sessions, also the notes of the driver); a missing part gives a fixed line; `round_path` is the copy of the plan of round `n` as the owner saw it last (`plan-round-<n>.md`; `write_explain(shown=True)` keeps it), and `change_part` names what changed since the last round that has a copy; `render` with no place gives the text of a draft (`qexplain`); `decide_question` gives the arguments of `Implement the plan now?` (the usable places of `AP place`, `usable_places`, then `Revise the plan` and `Stop here`; the reason names the folder, the why, the files that move and a place that is not usable; None when no place can hold the run); `pr_body` writes `<flow folder>/pr-body.md`, the `body_file` of the publish (the plan title, the goal, the state of each task, the line `(autopilot)`; at most `conductpr.LIMIT` characters), from the plan where it is now (`simplestory.plan_path`), or from the `title` and `goal` of the story record when the file is gone; `head_of` gives the title and the goal of a plan; the texts follow the choice of `flow publish-choice`; it imports `common`, `conductpr`, `design`, `epicexplain`, `flows`, `ini`, `layout`, `place`, `plancheck` and `simplestory` |
| `qexplain.py` | the explanation in the text of a question, for the revision that it asks about, with no model ("The Explanation of a Question"): `begin` gives a new start question or draft question its field `explain`, and `of_plan` makes the one of an implement question (with the round and the place); `write_draft` writes `<flow folder>/draft-explain-<n>.md` (n: the number of the question; `draft_path` gives its path) for the draft file that the user sees; the mode of the session selects the text of an epic (`epicexplain.render`) or of a plan (`simpleexplain.render` with no place, and only the decisions of the plan sessions of its story); the first lines say that it is a draft, and also that `accept` takes the draft with no edit when the user edited it; `outdated` finds a source that changed, `update` writes the explanation again (never for an epic that changed: a yes approves one revision), `refresh` does it in a pass of the conductor and takes the queue lock only for a change, and `save_seen` keeps the source as the owner sees it; it imports `common`, `delivery`, `epicexplain`, `events`, `flows`, `qsource`, `simpleexplain`, `simplestory` and `watch`; `questions`, `conductprompt` and `simpledecide` import it |
| `promptkind.py` | the kinds of the sessions whose prompts the conductor handles (`Kind`: `DESIGN` and `PLAN`) and what one prompt is: `kind_of` (`login`, `supervisor`, `default`, `review`, `draft` or `decision`), `handled_key` (its key in `handled`), `subject_of`, `event_of` and `event_text` (the subject, the event and the text of its decision), `open_changes` (the open change requests that the session can get) and `review_tools` (the executor and the review tool of a plan session). It writes nothing; `conductprompt` gives each name again; it imports `answers`, `capabilities`, `changes`, `common`, `conductanswer`, `decidejob`, `flows`, `gate`, `patterns`, `simplestory` and `supervisor/` |
| `conductprompt.py` | the prompts of the design session (kind `DESIGN`, Story 4) and of a story plan session (kind `PLAN`, Story 11) that the conductor runs: `handle` takes the open prompt and does what its kind needs, once (the key of `handled_key`: `<session id>:<prompt id>:<sha1 of answers.prompt_key>` in `handled` of `conductor.json`): a review pick or a findings question of the design session takes the Story 3 default at once (`supervisor.prompts.fallback_answer`), and of a plan session takes the answer of a rule of the user (`conductrules.review_answer`, logged `by autopilot` with the rule as the reason), else a decision model (event `review-choice`); a draft in the checkout gets a decision model. If the review is routine, the model applies the recommendation. A critical review uses its normal response time (`design` or `draft`). If the model gives up or the review file is unavailable, the conductor queues the review. An open change request takes priority (`draft_changes`: `changeapply` answers it); the job of a question prompt names the open changes (`open_changes`); `Start the first story now?`, `Continue with plan implementation?` and a login prompt get nothing; each other prompt gets a decision model (event `design-prompt` or `plan-prompt`); a prompt of a story run session gets one queue question with no model (`ask_run`: policy key `runtime`, the safe answer of `fallback_answer` as the recommendation; a text prompt has none, and its key is `recovery`); while no decision start is left for the story of the session (`decidebudget.session_has_start`) no model starts for a new prompt: a review prompt takes the answer of `conductanswer.no_start`, a plan draft keeps its queue question with `accept`, and each other prompt gets one queue question like a run prompt (`ask_no_start`, never a stop answer); a question of a text prompt that ended with no answer gives the action `stop` with the cleaned prompt (`no_reply`); a review prompt whose decision gave up with no start left takes the same way and cancels an open driver question (`out_of_starts`); while the decision runs, `hold` posts the message of `AP extend --never`, so the safety deadline answers nothing; an `answered` outcome is logged with `trivial: true` (the `⏩` line of `flow next`), `asked` needs nothing more, and `gave-up` waits for the driver question (`Try the decision again`: one new decision; `Stop the story`: the action `stop` for the caller, with `by`, the sender of the answer: only `user` stops the flow; a free reply of the user counts as a retry; a timer that takes the retry leaves its mark, and a cancel or a question that is not asked again gives `stop`); a decision whose record is lost: `closed` needs nothing more, and `unrecovered` gives the action `stop` with `by: recovery` for a story of `steps` (it is blocked), else the driver question of `decidelost.asked` and then the way of `gave-up`; `catch_up` advances the decisions of the closed prompts of one kind and abandons them (a prompt that still waits in its session is not closed: `conductanswer.still_open`); a quiet flow gets nothing, and `unhold` gives its held prompt a safety deadline again as the conductor exits; it also holds the helpers that the conductor modules share: `note`, `error_of`, `problem_of` (the error of a failed start) and `driver_question` (find the open driver question with the same text, else add one; a question that does not recommend the stop answer takes free text; with no recommendation its reason says what no reply does; none in a quiet flow); the helpers `session_folder`, `short`, `remember`, `logged`, `prompt_state`, `take_answer`, `answer_of` and `log_trivial` come from `conductanswer` under the same names (`chosen` is its `summary_of`), and the kinds with their helpers come from `promptkind`; it imports `answers`, `common`, `conductanswer`, `conductrec`, `conductrules`, `decide`, `decidebudget`, `decidejob`, `decidelost`, `flows`, `ini`, `promptkind`, `qcontext`, `qexplain`, `questions`, `retry`, `watch` and `supervisor/` |
| `conductanswer.py` | the answers that the conductor posts to an open prompt of a session with no model (Story 14): `take_answer` posts one answer at once (the handled value `default`, `rule` or `no-start`), logs it once `by autopilot` and writes the handled value (`remember`); a prompt that closed before a kill wrote the log line gets the missing line from the events of the session (`answer_of`, with the sender of the answer); `no_start` answers a plan review prompt when no decision start is left for the story of its session (`conductrules.no_start_answer`), with `trivial: true` (the `⏩` line of `flow next`), a fixed reason with the story id (`no_start_reason`, no `trivial:` prefix) and no key `decision`; it reads what an answer to a driver question means for one story (`by_of`, `summary_of`, `is_stop` and `user_stops` come from `conductrec` under the same names; `blockable`: the story is a story of `steps`; `free_text`: a free reply of the user to a question of the kind `question`, which is no option and no stop word; `goes_on`: such a reply to the driver question of a decision that gave up counts as a retry); it also holds the small helpers that `conductprompt` re-exports (`session_folder`, `short`, `remember`, `logged`, `prompt_state`, `log_trivial`, `LOCK_WAIT_S`), `RECOVERY` (who blocks a story whose lost decision has no result) and `still_open`: a handled prompt still waits, or nobody knows it now (when `state.json` of the session is lost, the state mirror gives it back first, and a session with no record at all is gone for good); it imports `answers`, `common`, `conductrec`, `conductrules`, `decidebudget`, `flows` and `watch`; `conductprompt`, `conductstop`, `changerun`, `decidelost` and the end stages import it |
| `conductstart.py` | the start of a story in the conductor (Story 4 of the retry epic): `starts_again` (the user queued the story again, or a change request came before its resume), `begin` (the first record of a story in the stage `worktree`) and `worktree` (`steps.open_step`, then `ready_worktree`); a story that is queued again stops the old plan and run session that still run (`conductheal.stop_old`: `control.stop_session`), because the launcher refuses a second plan session for the same story text; a story queued again keeps its session ids while an old session cannot be stopped, and it ends the open run-step journal of the story with the old run (`conductheal.drop_run_journal`); a story queued again whose newest run is `done` and has each change request (`done_run`) goes on with that run: its record has `resume` in the stage `worktree`, then the story is `running` in the stage `ran`, with no new plan and no new run, and a change request that comes before that starts new work (`late_change`); `ready_worktree` applies the rule of an open merge (`openmerge.settle_worktree`) before the next stage: a resume with a merge of the epic branch goes to the stage `merge` with its conflict, and a failed save asks the question `worktree`; `conductstory` gives the question function; a rebuilt story that goes on goes to the stage `run` with no plan stage (`continues`, `plan_verdict`, `USABLE`); it imports `changes`, `common`, `conductend`, `conductfail`, `conductheal`, `conductover`, `conductprompt`, `conductrec`, `decide`, `flows`, `guard`, `openmerge`, `plancheck`, `readiness`, `simplestory` and `steps` |
| `conductstory.py` | the story stages of the conductor (Story 11): `advance` makes one pass over the stories of the flow after `design start`: each ready story of `flows.ready_steps` (at most `flows.max_active` active, the one "next ready story" path) gets its worktree (`steps.open_step`; a slot that is full at that time, `flows.SlotsFull`, is no failed start: the story stays queued), its plan session (`plancmd.start_plan` in the worktree; the prompts go to `conductprompt` with the kind `PLAN`), the `plan check` of its plan file (`ready` or `warnings`), its run (`runcmd.start_run` in the worktree; a rebuilt story gets its checks first, `rebuilt_run`; a prompt of the run gets one queue question, `conductprompt.ask_run`) and the stage `ran` when the run is done; from there `conductend` runs the story (`owns`, `visit`); a story that ended in `flow.json` gets the stage `ended` (`conductend.end_stage`); a story that a batch of change requests owns (`changeapply.owns`) waits in each stage, also `ci` and `merge`; each step reads the story record and `flow.json` first and finds its earlier work (the plan session of the story that `superseded` does not name, the run session that the run-step journal marked), so a kill starts no second plan or run; each pass follows a resume through `guard.newest` and stores the new id; a failed start, a plan that `plan check` refuses or a lost plan session gets one driver question of the story (`Stop the flow`, and `Try again` or `Plan again`, which supersedes the plan session); a run that ended `stopped` with no newer run gets one too (`Stop the flow`, `I resumed the run`, `Keep the flow paused`; no recommended option and no timer), but a run that a batch of change requests stopped gets no question (`changeapply.owns`: the batch resumes it): the conductor never resumes it; a resume of the user while such a question is open cancels the question, and the conductor follows the new session; a newer session also wins over an answer that stops the flow (a timer answer in the sweep of the resume, or a question that a kill left cancelled); a plan session that failed on a usage limit gets the `plan` question too; a quiet or finished flow starts nothing; a failed run that no newer run of the story replaced goes to `conductfail`; `conduct` is one pass of the step `stories`: `advance`, then the claim `driver` (stage `plan` while a story plans and no story runs, else `run`), the watch lease of the newest plan or run session of each story (`watch_set`) and the end rule (`conductend.all_ended`, then `epic` and `finish`): the record is `done` only when each story ended in `flow.json`, else `waiting` (`running` when a story record changed) and the process polls; `unhold` gives the held prompt of each plan session a safety deadline again in a quiet flow; a plan session that a kill left with its `session.json` and no registered supervisor gets its supervisor (`conductheal.finish_launch`: `sessions.launch_reserved` with the same id: no watchdog restarts a session that no supervisor registered); the plan file of the runner must stay inside the story worktree (`conductheal.inside`), else it counts as no plan file; an open run-step journal is finished (`conductstory.recover_run`: `runcmd.start_run` resumes it, also when the run archived its plan) before the conductor adopts any run, also a recorded one (a replacement of the limit rule of an older CLI); a plan path that left the worktree since the check starts no run, but an open journal with a session finishes with the plan of its first start; an unreadable plan file counts as no plan file (`conductstart.plan_verdict`); `conductsimple` uses `plan_session`, `start_plan`, `watch_run` (the watch of a run with what follows a done one as a parameter), `ask`, `wait_ask` and `end_pass` for the virtual story of a SIMPLE flow, and `simpledecide` uses `ask`; the start of a story, also of one that is queued again, and its stage `worktree` are in `conductstart`; an answer `Stop the flow` by the user stops the flow, and by the timer (or a cancel) it blocks that story only (`conductstop.stop_story`); for a stopped run and for a prompt with no safe answer, `owner_action` gives the action of the problem; `ASKS` keeps the options, the reason and the option that the SIMPLE story recommends of each question, and `recommended` gives the one of the question (`Plan again` needs the task of the flow); `ask` asks no question when a timer took its option before (`conductgiveup.give_up`); a free reply to the question of the SIMPLE story counts as `Try again`; the reason of a question that has a timer ends with `No reply blocks this story only.`; it imports `changeapply`, `conductanswer`, `conductasks`, `conductend`, `conductepic`, `conductfail`, `conductgiveup`, `conductheal`, `conductprompt`, `conductrec`, `conductstart`, `conductstop`, `decide`, `flowdone`, `flows`, `guard`, `plancmd`, `questions`, `rebuild`, `runcmd`, `simplestory`, `uncommitted` and `watch` |
| `conductci.py` | the CI wait of a story in the conductor (Story 12), with no worker and no model: the field `ci` of the story ({url, sha, t}) names the request and the published commit that the story waits for, and the CI record of that commit (`commits[sha]`, `cicommit.look`) holds the wait and its result. `begin` writes the field once for each URL, `renew` gives a new one for a story that waits again (`recheck`), and `reset` is `Try again` (only the answer of the owner starts the wait of the commit again); `poll` makes at most one read of the host in a pass and gives the CI record: no request, an unreadable URL, a host with no support and a missing tool are failed reads, and they end in `unknown`; a result that permits no merge counts only when it was read after the `t` of the field; `merge_ci` gives the CI record of the published commit and request when it permits the merge, else None; `stale` (the field has another published commit than the story now: its failure is of an older commit); `last_read` is the last look at a story with no proof: one forced read, then the mark `last_look` in `flow.json` (no mark with no network); it imports `cicommit`, `ciwait`, `common`, `conductrec` and `flows` |
| `conductfix.py` | the fix cycle of the end stages (Story 12): the decisions `ci-failed` (subject: story, pull request) and `merge-conflict` (subject: story), with `skill` in `decidejob.EVENTS`: `handle` finds or starts the decision of the next attempt and follows it: `fixed` gives `FIXED` (`decidecheck` checked the real state); `asked` waits for the queue answer and puts it into the text of the next attempt, and a stop answer runs the stop path; `gave-up` waits for its driver question (`Try the decision again`: `FIXED` when the real state is good now, else the next attempt; each other answer: the stop path); `gave_up` first looks for the commit of the fix (`takes`, `conductprogress.open_stage`): it cancels the question, closes the problem and gives `TAKEN`, and the caller goes on at the open stage with the decision in `taken` of the same cycle (`with_taken`); `handle` counts a taken decision as used and starts the next attempt; `recovering` says that a taken commit is still on its way, `over` ends the cycle `ci-failed` after the checks of the published commit passed, and `solve` closes the problems of a cycle whose cause is gone; a fix that the driver found wrong (`decidecheck.REFUTED`) starts the next attempt with no question; a fix whose checks only the user can change (`decidecheck.NEEDS_USER`) gives `USER` and starts none; a fix whose checks have no result yet (`decidecheck.NOT_FINAL`) gives `LATER`, until the field `ci` of the story is newer than the start of the model (`read_after`); a decision whose record is lost: `closed` gives `CLOSED` (its commit has no check, so the caller reads the real state again), and `unrecovered` blocks a story of `steps`, or asks the driver question for the epic (`conductstop.unrecovered`, then `replied`); `gone` of the caller gives `FIXED` in place of an attempt or a limit question, when the user ended the cause (also after `Try the decision again`, before the check of the real state); one attempt is one decision, `fixtries` counts it and decides about the next one, and `begin` writes an accepted retry (`grant`) into the cycle before its decision starts; no attempt left, a question with no answer or a spent budget of the story (`story_decision_starts`) marks the cycle `exhausted` and asks the limit question of the story through the function of the caller (`ask`); `renew` (`Try again` of the owner) starts a new cycle: it moves `base` behind the last ref, so it can run twice (the timer gets one more attempt of the same cycle); `handle` looks first for a decision after the last ref (`unsaved`) and saves its ref (`keep`), before `gone` and before each read of the real state, so a kill starts nothing twice, no push is taken under its model and a new cycle takes no old decision; `event_text` gives the ids, the attempt, the count of failed checks or the conflict files (at most 20), the answer of the user and the open merge with its saved work (`work_lines`); `prepare` of the caller runs directly before a new attempt starts and gives that work (`openmerge`); a quiet flow starts nothing; `checked` gives the published commit and request that the newest `ci-failed` decision read before its check (those of the new CI record; the retry of `Try the decision again` saves its own read into the decision with `keep_sha`), and None while the record of that decision cannot be read: the caller waits, so no commit with no check merges; `idle` (no fix attempt of `ci-failed` can be open: none yet, or its limit is reached); `settled` follows the decisions of a merged story to their end (also one that a kill left out of the record) and cancels their open questions (the decisions are abandoned, so one that waits for a retry starts no model; `gone` abandons it too when its delay ends), False while a model runs; with `stop` it stops that model (`conductheal.stop_old`); a stop answer runs `conductstop.stop_story` (the user stops the flow, a timer blocks the story only); it imports `conductanswer`, `conductheal`, `conductprogress`, `conductprompt`, `conductrec`, `conductstop`, `decide`, `decidecheck`, `decidelost`, `decidetries`, `epicstory`, `fixtries`, `flows`, `questions` and `retry`; the epic is the story `epic`: the same cycle, `request_of` (its final request), `checked` (the head of the branch) and `epic_text` (the work goes to `epic/<slug>`: a normal push, no rebase, no force push, no write to the base, and no publish or merge command of a story) |
| `fixtries.py` | the attempts of one fix cycle in the retry rule (Story 4 of the retry epic, "The accepted retry"; step `fix` of `retry`: the subject is the story id or `epic`, the cause is `<event>:<base>`, the id of a try is the decision ref): `attempts` (1 + `fix_retries`), `used`, `count` (an attempt started; the earlier attempts of a cycle of an older version count too), `fail` (no good fix: the state `waiting`, `ready` or `spent` decides about the next attempt), `reopen` (its commit goes through the stages), `grant_of` (the question and the author of an accepted retry), `permit` (the grant of the next decision, or why none can start), `extra` (an attempt that uses the `allowance` of the timer), `record` (the problem of a cycle with no attempt or no start left) and `solve` (a verified fix); it imports `conductanswer`, `conductrec`, `conductstop`, `decidebudget`, `decidetries`, `epicstory`, `flows` and `retry`; only `conductfix` imports it |
| `conductprogress.py` | how far the work of a story is in its end stages, from the real state (Story 4 of the retry epic, "The stage progress"): `fix_commit` (the commit of a complete fix in the worktree, or None: newer than the commit at the start of the decision, no open merge, no changed tracked file, and for `merge-conflict` with the other side of the conflict; it makes no network call), `pushed` (`flow.json` and the head of the request have the commit), `merged_there` (the epic branch has it), `open_stage` (the first stage that is not complete: `FIX`, `RAN`, `CI` or `MERGE`), `head_now` (the commit before the model of a decision starts) and `save_conflict` (the two commits of a conflict, `progress.conflict`); it imports `conductci`, `conductrec`, `epicstory`, `flows`, `openmerge`, `readiness`, `remotes`, `steps` and `uncommitted`; `decide`, `conductfix`, `conductend` and `conductepic` import it |
| `conductpr.py` | the text of the epic pull request (Story 12), with no model: `body` gives the title of the epic, its goal (`epicexplain.goal_text` of the epic file in the epic worktree), the story table (story, title, state, pull request, merged commit) and the last line of `design publish`; at most `LIMIT` (8000) characters: whole rows go from the end of the table, and one line gives their count (`fitted`, also for `simpleexplain` and `finalpr`); a missing or unreadable epic file gives the title and the table only; for a request from a pushed commit (`epicdirty`), `body` reads the epic file from that commit (`git show`) and adds one line that names the commit and the branch (`PUSHED`); it imports `common`, `designmove` and `epicexplain` |
| `conductpush.py` | the newest commit of a story branch before its merge (Story 12): `unpublished` (the tip of the local branch is not the published commit), `pushed_elsewhere` (the branch on the remote, `remote_tip`, is not the published commit, or Git cannot read it: the checks can belong to another commit) and `fast_forward` (takes the commits of the remote into the story worktree under the publish lock, with no commit of its own, or gives the problem); `newer` joins the first two and leaves out a commit that the epic on the remote already has (`in_epic`); `new_on_remote` (a commit that somebody pushed: the CI fix starts no attempt); `publish_story` runs `publish.publish_run` in the story worktree and gives its result or its problem (`REFUSALS`); `conductsimple` calls it with no story, its own title and text, and the reason of a draft (`draft`); `take_epic` fast-forwards the epic worktree (`epicmerge.take_remote` under `git_lock`) before a conflict fix that no `design merge` found, or gives the problem; `merge_story` runs `epicmerge.merge_step` the same way (`expect`, `expect_pr`: the commit and request whose checks passed; another published one gives `{'changed': True}`, and `{'waits': True}` says that the merge of the base must end first); `published` (the last publish of the story ended, for this run) and `open_op` (its journal is open); `behind` (no `published`, or `newer`: the story goes back to `ran`); `offline` (a refusal with no network asks no question: the address of the remote does not answer, and Git cannot read it; `no_network` is the same check for any remote and branch, and it ends after `network_wait` with a problem); `went_through` (a step worked: the network waits of the flow end); it imports `common`, `conductprompt`, `decide`, `epicmerge`, `epicstory`, `flows`, `gitlock`, `journal`, `netwait`, `openmerge`, `publish`, `readiness`, `remotes`, `retry` and `steps` |
| `conductend.py` | the end of a story and of the epic in the conductor (Story 12): it gives the names of the end rule (`conductover`) to its callers; the end stages: `owns` (the story has no question of another module and its run is over, or it has a question of this module: `WHYS`) and `visit`, one step of a pass: `publish_stage` (stage `ran`: `conductpush.publish_story`, skipped by `conductpush.published`; with a merge of the epic branch open in the story worktree it publishes nothing, and the story goes to the stage `merge` with its conflict), `ci_stage` (`conductci.poll`, the event `ci-failed`, and `no_proof` for each other result: the problem of the class `ci` with the action of the owner, then the step `blocked` with the commit in `no_proof` and with a conflict in `saved_conflict`, with no question; the `ci-failed` cycle with no attempt left ends the same way), `merge_stage` (`merge_now` runs `conductpush.merge_story` only with a proof: `proof_of` gives the commit and request whose CI record permits the merge, or the commit alone when the epic on the host has it, when its remote has no host or when a kill stopped this merge; else `recheck` sends the story back to `ci` with new fix cycles; for a record of an older commit (`conductci.stale`) with no fix attempt open it keeps the used attempts, and so it does for a fix whose decision is lost but whose work is done (`conductfix.CLOSED`), unless the story is merged; the event `merge-conflict`, whose `fixed` is a published resolution: `resolution` ends the fix cycle, and `recheck` waits for its checks before the merge; a conflict that the user merged on the host needs no decision; with `openmerge.base_first` it does nothing but one note, because the merge of the base goes first; `fix` puts the saved merge work of the story back with `openmerge.story_work`) and `close` (a merged story: its decision ended, its open question is cancelled, its cleanup gets one more try); a story with a commit that no publish recorded, here or only on the remote, or with a publish that did not end (`conductpush.behind`), goes back to `ran`, because the merge takes the published commit; `follow_run` sends a story with a newer run back to the stage `run`; `release` stops the fix model and cancels the questions of a story that leaves its end stages with no merge (a newer run, a requeue, `failed`); `go_on` sends a story to `ran` with the commit of a used decision (one write); each stage writes its entry of `progress`; `ask` and `wait_ask` are the driver questions (`ASKS`, `ask_text`: fixed text and ids): `Try again` resets the cause (`conductfix.renew`, `conductci.reset`) and then clears the question, each other answer runs the stop path; `last_look` runs when each story ended and before the epic gate: `late_merge` reads the checks of each story with no proof one more time (`conductci.last_read`), merges it when they permit the merge now, and writes `solved` for its problem; it holds the gate for one more pass after a merge and while a look has no result; the end of the epic is `conductepic` (its questions are in the record field `epic`, not in `ask`); an answer `Stop the flow` of a story question stops the flow when the user gave it, and blocks that story only when the timer gave it (`conductstop.stop_story`); it imports `changeapply`, `ciwait`, `common`, `conductanswer`, `conductasks`, `conductci`, `conductfix`, `conductover`, `conductprogress`, `conductprompt`, `conductpush`, `conductrec`, `conductstop`, `decide`, `epicmerge`, `flowdone`, `flows`, `openmerge`, `publishretry` and `retry`; `conductepic` imports it for `changes_open`, `drop_ask`, `enabled` and `renewed` |
| `conductover.py` | the end rule of the conductor (Story 12): `ended` (a story of `flow.json` that is `done`, `failed`, or `blocked` with no `conflicts`), `conflicted` (a story with an active merge conflict: it keeps its stage and the flow does not end; a `saved_conflict` does not count), `merged` (a `done` story whose record is still in an end stage), `all_ended` (each story ended and none waits for `close`), `end_stage` (the stage `ended`, once, with a note) and `changes_open` (a change request still has work: `changeapply.route` runs and the end waits, before the epic step and the final pull request) and `finish` (waits for `changes_open`, then the record `done`, the note `the stories ran`, the leases and the claim released); `mark_ended` is the stage `ended` of one story: it closes the fix cycles of the story in the same write; before that write, `flowdone.write_story` records the problem of a `failed` or `blocked` story (`finish` calls `flowdone.write_stories`), and `solve_stories` solves it for a merged one; `enabled` is False only with the test-only `AUTOPILOT_END_STAGES=off` and a state root in a temp folder; `renewed` gives the end-stage fields of a story whose work starts again (no CI record, a new decision cycle that keeps the old refs; `progress` stays), and `recovered` gives those of `publish_again` and `recheck` (the same cycle while a taken commit is on its way); `drop_ask` cancels the open driver question of a story; `stop_answer` finds the stop answer of the user to the question of a `ci-failed` cycle, for a story with a new request; it imports `changeapply`, `common`, `conductfix`, `conductprompt`, `conductrec`, `endpass`, `flowdone`, `flows`, `questions`, `retry` and `watchdogjob`; only `conductend` imports it |
| `conductepic.py` | the end of the epic in the conductor (Story 12 and Story 14, Part B): `epic` is called by `conductstory` when each story ended (with no merged story, `flowend.close` ends the flow with no request and one note, "The epic step"): `flowdone.keep_open` marks the flow `reopened`, `conductepicask.opened_by_hand` ends an open question `epic-no-pr` after a publish by hand, then the gate runs in each pass: `open_cycle` (a fix cycle of the epic that is open goes on first: `due`, or a decision with no saved ref: `conductfix.unsaved`), `base` (first `epicdirty.look`: files that are not committed hold this step and the publish; then `mergedrequest.take` when each story ended, and `merged` for a merged request; then `epicsync.sync` under the retry rule (`publishretry`, cause `sync_cause`): the base into `epic/<slug>`, pushed, at most once for each `ciwait.POLL_S` unless the branch has a new head: `epicready.sync_due`, with the time in `epic.synced`; a conflict goes to the cycle `merge-conflict`, a lost network waits, a temporary server error gets new tries, the last one or another refusal asks `epic-publish`), `request` (first `mergedrequest.take`, then the clean-up `flowclean.tidy`, then `steps.publish_epic` with the text of `conductpr` and `close=False`, under the retry rule, until `flowdone.epic_published`; a draft with the list of the problems while `flowend.blocking` gives one), then `checks` (`epicready.read` for the head of the branch, at most one read of the host): `ready` runs `conductepicend.ready`, the last look and the end of the flow; `not_ready` acts on each other verdict, also on one of the last look: `conflict` and `failed` run `cycle` (`conductfix.handle` on the virtual story `epic`: a push of the user goes to `conductepicpush.take`, `fixed` renews the cycles, sets `base_since` and waits for the checked commit, `later` reads the checks again, and `closed`, a lost decision whose work is done, counts as `fixed` for a conflict and removes the field `ci` for failed checks, so the gate reads the new head; before an attempt of `merge-conflict`, `prepare` saves the two commits and `openmerge.epic_work` puts the saved work back; `land` pushes a merge that the model committed and did not push, and ends the cycle), `wait` changes nothing, `user` asks `epic-user`; the field `ci` and the `fix` cycles are in `stories['epic']` of `conductor.json` (`epicstory`), and the CI record of each head is in `commits`; after `retry.base_limit` merges of the base in a row (`epicsync.base_merges`), `base` keeps the base out and writes one note for the last head, but it makes the one merge of a due `last_merge`; after `merged`, the gate runs no step until `ciwait.POLL_S` passed (`Conductor.end_held`); `no_proof` writes the problem (`conductasks.write_problem`) before it asks `epic-user` (for `closed`, `conductepicask.read_merged` reads the recorded request first), and `conductepicend.ready` writes `solved` for it; its questions are in `conductepicask`; a restart reads Git and the host again; `stage` writes each news line once as a note with the key `epic_stage` (`epicstage.write`: a restart repeats none); `base_cycle` goes on with an open cycle `merge-conflict` while stories are left, with no limit question (a refused sync asks `epic-publish` then too); it imports `ciwait`, `common`, `conductasks`, `conductci`, `conductend`, `conductepicask`, `conductepicend`, `conductepicpush`, `conductfix`, `conductpr`, `conductprogress`, `conductprompt`, `conductpush`, `conductrec`, `epicdirty`, `epicready`, `epicstage`, `epicstory`, `epicsync`, `finalpr`, `flowclean`, `flowdone`, `flowend`, `flows`, `mergedrequest`, `openmerge`, `publishretry` and `steps`; only `conductstory` imports it |
| `conductepicend.py` | the end of the epic gate ("The last look at the final request"): `ready` makes the last look at the final request and then ends the flow. `moved` looks at the remote: a new commit of the base or of the epic branch, or no answer, clears `epic.synced`, and at the limit of the base merges (`under_limit`) it sets `epic.last_merge`. Then `conductepicask.read_proof` reads the proof (`unproved` acts on none, but not when `branch_moved` sees a new head of the epic branch since the checks), and `epicready.last_read` reads the conflict and the checks. A verdict that is not clean goes to `not_ready` of `conductepic`. After a clean one, `ready` solves the problems of the epic step, writes `ready to merge` and calls `conductepicask.closed` (`flowend.close`: the flow is `done` now; a live session keeps it open with one note). It keeps in memory the time of an end that had to wait (`Conductor.end_held`), so the next last look comes `ciwait.POLL_S` later. A merged request has no last look; it imports `ciwait`, `common`, `conductasks`, `conductepicask`, `conductfix`, `conductprompt`, `conductpush`, `conductrec`, `epicready`, `epicstage`, `epicstory`, `epicsync`, `flowend`, `flows`, `publishretry` and `retry`; only `conductepic` imports it |
| `conductepicpush.py` | a push of the user to `epic/<slug>` while a fix cycle of the epic is open ("A push of the user"): `user_pushed` is the `gone` of `conductfix.handle`: it reads the remote through `epicstory.new_push` (`ci-failed`) or `epicstory.push_ends_conflict` (`merge-conflict`), and `known_heads` gives the heads that are no push (the field `ci`, the last conflict, `head` and `end_head` of the newest decision; None for a record that cannot be read). `take` runs `epicsync.take_push`, writes one note, clears `epic.synced` and renews the cycles with no field `ci`, so the gate reads the checks of the push; a refusal asks `epic-publish`, and a lost network waits; it imports `conductasks`, `conductend`, `conductepicask`, `conductfix`, `conductprompt`, `conductpush`, `conductrec`, `epicstory` and `epicsync`; only `conductepic` imports it |
| `conductepicask.py` | the questions of the epic step (Story 8 of the retry epic, "The epic step") and the close at the gate: `ask_epic` asks one question (`epic-publish`, `epic-no-pr`, `ci-failed`, `merge-conflict` or `epic-user`, also with the text of a missing proof or of missing parts) with its recommended option, and its id goes to the record field `epic` ({pr, ask, synced, base_since, last_merge, dirty, refused, tried, error}: `epic_record`, `save_epic`); when a timer took this option before (`taken`), it asks nothing and calls `conductgiveup.give_up`; `wait_epic` acts on the answer: `Try again` and a free reply renew the tries, the cycles and the CI record, `Finish with no pull request` is `finish` (`flowend.close`; a timer answer of `epic-no-pr` holds the operation lock of the final request, and it does not close with a recorded request or after `stopped_since`: the journal `final-request` of a publish that did not end, or one that cannot be read), and each other end goes to `conductstop.stop_story` (only an answer of the user stops the flow); `opened_by_hand` ends the question `epic-no-pr` when `flow.json` records a final request or a kill stopped a publish (`stopped_publish`, from the record field `tried`), and gives the publish new tries; `closed` ends the flow after a clean last look and cancels an open question; `read_proof` reads the proof of the request in that look, as one try of the retry rule; `read_merged` reads a merged request for the gate under the retry rule of the base sync; it imports `common`, `conductanswer`, `conductasks`, `conductci`, `conductend`, `conductfix`, `conductgiveup`, `conductprompt`, `conductpush`, `conductrec`, `conductstop`, `epicdirty`, `epicready`, `epicstory`, `flowdone`, `flowend`, `flows`, `journal`, `mergedrequest`, `prhost`, `publishretry` and `retry`; `conductepic`, `conductepicend` and `conductepicpush` import it |
| `flowend.py` | the one end of a flow (Story 8 of the retry epic, "The end of the epic step"): `close` ends a flow with stories: it solves the stale problems (`solve_stale`), writes the open ones into the final request (`settle`, through `finalpr.apply`), removes the merged work (`flowclean.tidy`, the last part of `settle`) and makes the flow `done` (`flowdone.close`); a live session, or a write that waits for its next try, holds it; `report` is `reportmodel.step` for a caller of `close`, and `note_waits` logs one time that a live session holds the end; `blocking` gives the open problems that make the request a draft while the gate goes on; `end` is `conductgiveup.end` with `last_writes`: each open story is `blocked` (`end_stories`; a requeue that comes first keeps the flow open), and the request opens from the pushed commits (`epicdirty.last_request`) when a story is merged and no request has the last state; the end of the design stage runs the clean-up only (`last_clean`); it never merges the request and does not watch it after the end; it imports `conductend`, `conductgiveup`, `conductprompt`, `conductpush`, `conductrec`, `epicdirty`, `epicstory`, `finalpr`, `flowclean`, `flowdone`, `flows`, `publishretry`, `reportmodel`, `retry` and `simplestory`; `conductepicask`, `conductepicend`, `conductepic`, `conductsimple`, `simpleend` and `conductor` import it |
| `conductasks.py` | the fixed texts of the driver questions of the stories: `stage_text` (the story stages), and for the end stages (Story 12) `ASKS` (the reason of each question of a story, `WHYS` its keys), `ask_text`, `WITH_NO_PROOF` (what happened and the action of the owner for a story with no proof for its merge: it asks no question; `proof_key` gives its key, `write_problem` writes the problem of a commit, also of the final request, and `solve_problems` ends it), `EPIC_ASKS` (the options, the reason and the recommended option of each question of the epic step; `epic-user` has no recommendation), `epic_text` (also the text about the missing parts of a merged request) and the option words (`STOP_FLOW`, `TRY_AGAIN`, `FINISH`); ids and fixed words only; `conductstory` imports it for the story stages, `conductend` for the questions of a story, `conductepicask`, `conductepicend`, `conductepicpush` and `conductepic` for the epic step, and `publishretry`; it imports `ciwait`, `conductfail`, `conductfix`, `conductpush`, `conductrec`, `epicstory`, `flows`, `prhost`, `retry` and `simplestory`; `cause_of` gives the names of the failed checks or the conflict files for the context of a limit question; `epic_fix_text` is the text of the limit question of the fix cycle of the story `epic` (`Stop the flow` or `Try again`) |
| `epicdirty.py` | the epic worktree with changes that are not committed (step `worktree` of `retry`): `look` runs in the gate step `base` of `conductepic`, before the base comes in and before a publish. It first finishes a publish that a kill stopped (`publishwrites.finish`). It keeps each other file (no commit, stash or restore), saves the exact files and the stage in `epic.dirty` of `conductor.json`, writes one note and counts one try for each `worktree_retry_delay` (`WAIT`). After `worktree_retries` new tries (`SPENT`), the gate calls `from_pushed`: it first reads the recorded request (`mergedrequest.take`: a merged one needs no new request and a complete one no worktree problem), else it runs the clean-up of the flow (`flowclean.tidy`), reads and fetches the head of `epic/<slug>` on the remote, verifies that it has the `merged_sha` of each `done` story, and opens or reuses a draft request from it (`prhost.open_pr`, a normal request when the host or the tool has no drafts), under the step `publish`. A missing story or `merged_sha` opens no request. It records `epic.pr` with `published_all` false, so the normal publish runs later. This path makes no commit, push or base merge and changes nothing in the worktree. Then it writes the problem `worktree:epic:<cause>` with the files, the backlog items that did not land and the design move, and the gate asks `epic-publish` (`epic-user` after a closed or merged request). A clean worktree renews the tries, solves the problem and removes `epic.dirty`. An open merge is not this case: it goes to the fix cycle. `last_request` opens the same request at an end with no result, once, with its own cause (`last-<cause>`). It imports `backlog`, `common`, `conductpr`, `conductprompt`, `conductpush`, `conductrec`, `designmove`, `epicstory`, `flowclean`, `flowdone`, `flows`, `gitlock`, `mergedrequest`, `openmerge`, `prhost`, `publishretry`, `publishwrites`, `remotes`, `retry` and `steps`; `flowend`, `conductepicask` and `conductepic` import it |
| `finalpr.py` | the draft state and the marked part of the final request (Story 8 of the retry epic, "The list of problems in the request"): `apply(flow, url, problems, keep_draft)` runs at the end of a flow, before the close. With a problem, it writes the marked part (`part`: at most `conductpr.LIMIT` characters, whole problems go from the end) at the top of the text and makes the request a draft (`mark`). With no problem, it makes the request ready and removes the part (`clear`). Each try reads the request first and holds the Git lock of the flow. It keeps the field `final` of `flow.json` (`url`, and the `state` None, `draft`, `no-drafts` or `ready`). It gives False while a try waits (`publishretry.attempt`). `code` puts the text of a problem into a code span; it imports `common`, `conductpr`, `conductprompt`, `conductpush`, `conductrec`, `epicstory`, `flowdone`, `flows`, `gitlock`, `localpath`, `prhost`, `publishretry`, `retry` and `simplestory`; `flowend`, `conductepic` and `reportinput` import it |
| `publishretry.py` | the common retry rule for a publish (step `publish` of `retry`): `attempt` is one try for a story, the SIMPLE flow or the epic (`DONE`, `WAIT`, `CLOSED` or `SPENT`): a temporary server error waits for `publish_retry_delay`, another error gets no new try, a lost network or a quiet flow counts no try, and the last failure writes the problem `publish:<subject>:<cause>` (`by_hand` gives its own action of the owner, and `what` its own words; `epic_words` names the epic branch and the reason). `finalpr` uses it for the draft state of the final request, with the cause `final-<ends>`; its tries count in a `done` flow too (`quiet`). The cause is the run session, or for the epic the merge commit of the last merged story (`epic_cause`); the base merge of the epic gate has its own one (`sync_cause`). `story_stage` is the stage `ran` of a story; the action of its problem (`story_action`) also names the requeue command, because a timer can close the question before the owner reads the report |
| `conductheal.py` | the repairs of `conductstory` after a kill (Story 11): `finish_launch` (a plan or run session with a `session.json` and no registered supervisor: `sessions.launch_reserved` with the same id; the problem text on a failure), `other_branch` (in a rebuilt flow, no supervisor starts while the folder of the session does not hold the branch of the story), `inside` (the plan file of the runner relative to the story worktree, none when it leaves it), `open_run_journal` (the record of the run-step journal of a story when it is still open), `open_worktree_journal` (the same for the new-worktree journal of a plan) and `last_run` (the newest run session of a story, for a simple flow: its run has no run-step journal), `completed_run` (the newest run of a story when it is `done` and no plan of the story is newer: a story queued again goes on with it), `plan_sessions` (the plan sessions of a story that its record does not supersede), `old_plans` (the recorded plan session and, for a story queued again, each unrecorded one, since a kill can come before the record) `stop_old` (stop the plan, run or decision session that the old work of a story leaves running, with the rules of `sessionstop.stop`; false when the stop fails), `old_runs` (the run session that an open run-step journal reserved and each active run session of the story, before the story record named it) and `drop_run_journal` (delete that journal after its run stopped, so the new plan never takes the old run back), `gone` (a plan or design session with no `session.json` and no `state.json`, also in the state mirror: the conductor takes it as ended with no result); the finders take the id of a simple flow too (`simplestory.of_story`); it imports `common`, `conductprompt`, `decide`, `flows`, `guard`, `journal`, `sessionlaunch`, `sessions`, `sessionstop`, `simplestory` and `worktree`; `conductstart`, `conductstory`, `conductfix`, `conductstop`, `changeapply`, `changerun`, `changeresume`, `conductsimple` and `conductor` import it |
| `conductfail.py` | the failed runs of the story stages (Story 11): each failed run gets a decision of the event `run-failed` (subject: story, session), also a long usage limit; `fixed` (`decidecheck.newer_run`): the conductor follows the newer run (`newer_run`); `asked`: the answer of the queue question starts one follow-up decision whose job text holds the question and the answer (`answered`), and a stop answer runs the stop path; `gave-up`: its driver question (`Try the decision again` up to `decision_retries` times and at least once, `Stop the story`); a decision whose record is lost: `closed` follows the newer run, and `unrecovered` blocks the story or asks the driver question (`conductstop.unrecovered`); no start left (the retry or the follow-up used): one driver question of the story (`Stop the flow`, `Try again`: one more start); a spent budget of the story (`story_decision_starts`): one driver question that names `AP resume` (`Stop the flow`, `I resumed the run`), since no model can start; each start finds its decision first, so a kill starts nothing twice; `catch_up` advances the decision of each failed run that a newer run replaced and cancels its open question; a stop answer runs `conductstop.stop_story` (the user stops the flow, a timer blocks the story only, and a story that no other story can replace ends the flow `incomplete`); it imports `common`, `conductprompt`, `conductrec`, `conductstop`, `decide`, `decidebudget`, `decidetries`, `flows`, `guard`, `questions` and `simplestory` |
| `conductstop.py` | the stop of one story: a timer never stops the whole flow (Story 14). `stop_story` is the one stop path of an answer that stops: an answer `by user` runs `conductor.stop`; the timer, another auto answer or a cancelled question `block`s the story of `steps` only (its sessions stop first, then `flows.set_step` writes `blocked` and moves `conflicts` and `conflict_sha` to `saved_conflict` in the same write, so `conductend.ended` is true; the step gets the id of the question in `block_cause`; the reason names the question, who ended it and `AP design step <id> --flow <flow> --state queued`; a session that cannot be stopped yet leaves everything as it is, and the next pass tries again; a story that ended already is no error; a block with its own action of the owner writes the problem of the story first), and a subject that no other story can replace (the SIMPLE story, the epic story, the epic step, the design stage, no story) goes to `conductgiveup.give_up`; `unrecovered` takes a decision whose record is lost and whose recovery gave no result: a stop answer that the user gave before stops the flow; else it blocks a story of `steps` (`by: recovery`), and for each other story it asks the driver question (`decidelost.asked`) before the path of `gave-up`, so the flow never stops with no question; `timer` and `reason_of` give the recommendation and the reason of a driver question of a story (the stop answer and `No reply blocks this story only.` for a story of `steps`; none for another); `retry` reads the answer to the driver question of a decision that gave up (`Try the decision again`, or a free reply of the user) and keeps the mark of a timer; it imports `conductanswer`, `conductgiveup`, `conductheal`, `conductprompt`, `conductrec`, `decidebudget`, `decidelost`, `flows` and `retry`; `conductstory`, `conductfail`, `conductfix`, `fixtries`, `conductend`, `conductepic`, `conductover`, `conductor`, `changerun` and `simpledecide` import it |
| `conductgiveup.py` | the end of a part that nobody can go on with (Story 8 of the retry epic, "The end of a part with no reply"): `give_up` writes the field `given_up` of the record in one write, and the next pass of the conductor runs `end` before each other step: one problem of the class `question` when no other open problem of the subject says why it ended (`write_problem`, `says_why`; the problem of an earlier end is replaced; the end pass has its own problem), the stop of each live session (`stop_sessions`; a report model goes on, except in the end pass), the writes on the host that the caller gives (`simpleend.last_writes`, `simpleend.lost_writes`, `flowend.last_writes`), the flow `done` and `incomplete` (`flowdone.close`), the record `done`, then the claim and the leases; a stop answer of the user before the writes on the host or before the close stops the flow instead (`endpass.stop_answer`, `conductor.stop`); a requeue that comes first keeps the flow open; `resume_action`, `prompt_action` and `next_command` give the action of the owner (`AP resume <session>`, the cleaned prompt, the command that queues a story again); it imports `common`, `conductanswer`, `conductheal`, `conductprompt`, `conductrec`, `decidelaunch`, `endpass`, `epicstory`, `flowdone`, `flows`, `guard`, `questions`, `retry`, `sessionstop` and `simplestory`; `conductstop`, `conductstory`, `simpleend`, `conductepicask`, `flowend` and `conductor` import it |
| `conductlaunch.py` | the detached start of the conductor (Story 4): `start(flow, by)` gives `AP flow conduct --flow F --by B` to the service manager of the user with the rules of `jobs.launch_job` (`AUTOPILOT_LAUNCH_METHOD=popen` in tests) and returns at once; the output goes to `<flow folder>/conductor/conductor.log`; `flowcmd` (a flow that gets the kind `simple` or `complex`, a requeue, a resume and a rebuild), `endpass` (`END`: the end pass) and the watchdog call it, so none of them imports `conductor`; with a plain start, a thread waits for the conductor, so a dead one does not look alive to the watchdog; it imports only `common`, `hostenv` and `jobs` |
| `conductwatch.py` | the conductor pass of the watchdog (Story 4): for each flow with a `conductor.json` (`watch_pass`) a lost conductor with work left starts again through `conductlaunch.start(flow, 'watchdog')`, detached and with no timed child, no commit and no fetch; `conductor_retries` starts (5 by default) with no progress end the restarts (`refused`: one flow log line and one wake line that names `flow next`, not `flow recover`), and the same check starts the end pass (`end_flow`, "The end pass"); a flow with the mark `reopening` has work, also a `done` one; `has_work` keeps the watchdog alive while a conductor has work left, live or lost, and while a flow waits for its end pass; the keys of a check are `conductor <flow>`; it imports `common`, `conductlaunch`, `conductrec`, `endpass`, `flowdone`, `flowreopen`, `flows`, `guard`, `termlease` and `wake` |
| `conductentry.py` | the process of `flow conduct`: a flow that is due opens again first (`open_again`; a refusal keeps the open question of the epic step), why a flow needs no conductor (`idle_reason`), the process lock `conductor.lock` (a second conductor exits with `busy`; only a start by a requeue waits for it), the run of `conductor.Conductor`, one more run when the flow is active and the record is not final after the lock is free (so a requeue at the end of a conductor is not lost), the start of a service manager (`--env-file`) and the parser; a start `--by end-pass` ends the flow (`endpass.begin`; after a stop answer of the user it runs no `Conductor`, and the answer is `idle`), and a start of the owner takes the flow back first (`endpass.take_back`); it imports `common`, `conductlaunch`, `conductor`, `conductrec`, `endpass`, `flowcmd`, `flowreopen`, `flows`, `jobs` and `simplestory`; only `cli` imports it |
| `conductor.py` | `flow conduct` (Story 4): the conductor process of a complex flow runs the design stage with no worker and no chat; it holds the claim and lease of the label `driver` and the `worker.json` watch lease of the design session (through `conductlease`); it finds or starts the design session (`designsession.start_create` with the `cli_args` of `flow.json`, never a session that `superseded` names), hands each prompt to `conductprompt`, runs `design check` on the epic of the result line and a `design-format` decision on a not-ready epic, (a lost one with no result: one driver question, `conductstop.unrecovered`) and leaves the design review and `design start` to `conductreview`; a start by the watchdog continues at the step of the record and keeps its state; a session with no result line, no file or no records (`conductheal.gone`), a start that fails and a failed `design start` get one driver question (`Stop the flow`, and `Start the design again` or `Try again`); after `design start` it goes on with the step `stories` (`conductstory.conduct`, Story 11), which `step` checks right after the driver question, after `changeapply.route` (the change requests, Story 13: also in a quiet flow and at the end of the stop path); the stop path writes the record `stopped`, releases the claim and the lease and then calls `flowcmd.stop_flow`; its driver questions recommend the option that goes on (`GO_ON`): a timer takes it one time, and the next failure ends the flow `incomplete` (`conductgiveup`); only an answer of the user stops the flow, and a free reply counts as `Try again`; each pass first ends the questions whose time is over (`askdeadline.expire`), and after each pass `busfacts.sync` posts what changed; a SIMPLE flow that the user ended with `AP publish` still loses the list of problems of its request (`conductsimple.close`, while the record is open); it imports `askdeadline`, `busfacts`, `changeapply`, `common`, `conductanswer`, `conductgiveup`, `conductheal`, `conductlaunch`, `conductlease`, `conductprompt`, `conductrec`, `conductreview`, `conductsimple`, `conductstop`, `conductstory`, `decide`, `designsession`, `epicexplain`, `flowcmd`, `flowdone`, `flowend`, `flowresume`, `flows`, `guard`, `qnudge`, `questions`, `reportmodel`, `retry`, `simpleend`, `simplestory`, `watch` and `watchdogjob` |
| `conductreview.py` | the design review of the conductor (moved out of `conductor.py`): `review` asks the start question once (`find_review` finds the one of the same revision) and acts on its answer; an epic that changed while the question is open, or a question about a revision that did not pass the check, cancels it (reason `CHANGED`), and `review_again` goes back to `design check`, also for an epic that changed after its check or after the yes (`changed_since_review`); `start_epic` runs `design start` after a yes (a restart after its end runs it no more: `designstart.finished`) and releases the design claim; `check_epic` is `design check` with each part for the owner and the blob of the epic; it imports `common`, `conductprompt`, `conductrec`, `decide`, `design`, `designstart`, `epicexplain`, `flows`, `qsource` and `questions`; only `conductor` imports it |
| `conductsimple.py` | the passes of the conductor over a SIMPLE flow (Story 15): `conduct`, which `Conductor.step` calls after its checks of a quiet flow and of a final record; one pass does one step of the virtual story, then sets the claim `driver` to the stage of the story (`plan`, `explain`, `decide`, `run`, `publish`), the watch lease and the record state (`conductstory.end_pass`). The stage `plan`: a flow with a task gets one plan session with no `step` in the flow repository (`conductstory.plan_session` and `start_plan`, the same rules as a story of an epic: prompts with the kind `PLAN`, a long usage limit, a lost session, a resume, a kill between the start and the record); a flow that started with a plan file (`simplestory.given_plan`) gets the `plan check` only. A usable plan (`check`, also for a revised plan) puts `plan_file`, `title` and `goal` into the story record, drops the question, the places and the open revision of the plan before it, and goes to the stage `explain`, with `[timeouts] decide = 0` to `decide`. An unusable one gets one driver question (`Stop the flow`, `Plan again`); `Plan again` puts the old session or the path of the given file into `superseded`, and a new plan session starts from the task. The stages `explain` and `decide` are in `simpledecide`. The stage `run` finds its run first (an open new-worktree journal, the recorded run, `conductheal.last_run`), else it starts `AP run` in this process (`runcmd.start_simple_run`) with the arguments of the chosen place and the runner flags of the flow; `conductstory.watch_run` watches it as the run of an epic story (prompts, a resume, a stopped run, `conductfail`). Before it finishes the start of a run with no supervisor (`unstarted`), it reads the final request: a merged one ends the flow with no start (`end_merged`). The stage `publish` publishes a run that ended `done` once, with the text of `simpleexplain.pr_body` and the `publish_choice` of the flow: `published` in the story record, the `publish` of `flow.json` or `publish.ended_publish` shows an earlier one. A refused publish gets one driver question (`Stop the flow`, `Try again`), but none with no network (`offline`) until `network_wait` is over; its problem names the run branch (`by_hand`). `simpleend` ends a flow that nobody can go on with. `close` ends the flow after the publish, then the record is `done`. Before each end, `flowend.settle` gives the request its draft state and its list of problems (`finalpr.apply`), and a write that waits holds the end; there is no CI wait and no merge. `changeapply.route` runs first in each pass and once more at the end; a batch that owns the flow holds each stage, and `changed` checks the plan after a batch with no run. It calls no runner gate; it imports `changeapply`, `changerun`, `changes`, `common`, `conductend`, `conductfail`, `conductheal`, `conductprompt`, `conductpush`, `conductrec`, `conductstart`, `conductstory`, `control`, `decide`, `flowdone`, `flowend`, `flowreopen`, `flows`, `guard`, `layout`, `place`, `publish`, `publishretry`, `questions`, `remotes`, `reportmodel`, `runcmd`, `simpledecide`, `simpleexplain` and `simplestory`; `conductor` and `simpleend` import it |
| `simpleend.py` | the end of a SIMPLE flow that nobody can go on with (Story 8 of the retry epic): `end` runs `conductgiveup.end` with the last writes of the flow. `last_writes` (the field `given_up` of the conductor): one publish of the failed run (`publish_failed`; `failed_run`: never one that the owner stopped) as the `publish_choice` says, with its own check (`conductsimple.unpublished`); a run that the owner started since then wins. `lost_writes` (the end pass, "The end pass"): one publish of the newest run (`lost_run`), also a `done` one. Then `flowend.settle` gives the request its list of problems. It imports `changeresume`, `common`, `conductend`, `conductfail`, `conductgiveup`, `conductheal`, `conductrec`, `conductsimple`, `conductstory`, `endpass`, `flowend`, `flows`, `guard`, `publishretry` and `simplestory`; only `conductor` imports it |
| `simpledecide.py` | the explanation, the implement question and its answers of a SIMPLE flow (Story 15): `explain` finds the place (`place.implementation_place`), writes `plan-explain-<n>.md` (n = `revisions` + 1), puts the offered places into the record (`places`) and asks `Implement the plan now?` once (`asked_before` finds the question of a kill by its sender, its text and its details file; a question of a plan that a new one replaced gives the round the next number); `follow` acts on the answer: a place goes into the record (`place`, with its `run_args`) and the story to the stage `run`, `Stop here` runs the stop path (the flow log names the plan and `AP run --plan`), a cancelled question comes again, and `Revise the plan` opens a round (`revise` in the record): the text of the answer, else a question with no recommendation and the key `recovery` (`Revision <n> of the plan: what must change?`), then one `plan-change` decision of `changerun` in the flow repository, the plan check again and a new explanation with a new question; the answer to a question of the model starts one more decision, and a second question, no answer or `Drop the change` ends the round with no change (`no_reply`: no answer also writes a problem of the class `change`, which the next answer of the user to the implement question solves); `gave-up` follows the driver question of `decide`, and a lost decision with no result (`unrecovered`) follows the one of `decidelost`; with `[timeouts] decide = 0` (`implements_unasked`) `take_place` takes the recommended place with no explanation and no question, and writes one log line by `auto` with the reason `decide = 0`; with no usable place there is one driver question (`no_place`: `Stop the flow`, `Try again`, or free text), and `conductstory.wait_ask` handles its answer; a change request of the user comes before the question: `take_changes` starts the batch of `changerun` with no run to stop, and `withdraw` ends a question that is still open; a stop answer of a decision question without the user (an old timer, a cancel) is a retry, and a model question that a timer answered with a stop word ends the revision with no change; it imports `changeresume`, `changerun`, `changes`, `common`, `conductanswer`, `conductprompt`, `conductrec`, `conductstop`, `conductstory`, `decide`, `decidebudget`, `epicexplain`, `flowdone`, `flows`, `place`, `publishretry`, `qcontext`, `qexplain`, `questions`, `retry`, `simpleexplain`, `simplestory`, `timing` and `worktree`; only `conductsimple` imports it |
| `flowcmd.py` | `flow start` (`begin_flow`, which raises `FlowError` for a request that cannot start), `flow kind`, `flow publish-choice`, `flow status` (it adds the `epic_stage` of `epicstage.view`), `flow pause` (`pause_flow`), `flow stop` (`stop_flow`, which calls `side.mark_stopped`), `settle_stop` (a `stopping` or `pausing` flow; for a stop, it reads the state again under the queue lock, and it cancels the questions before it writes `stopped` with the record `report_line`), `halt_sessions` (the sessions that `flow resume` continues, with `batch_runs`: the stopped run of a change batch that `flow stop` ends), `flow cleanup`, `flow done` (`finish_flow`) and `design publish` (`publish_design`), both with the clean-up of the flow, `design check` (with the lease), `design step` (also the requeue of a flow with a conductor record: `requeue`) |
| `flowhalt.py` | the halt record of a flow (`halt` of `flow.json`): `set_halt` writes what holds a stopped or paused flow, `halt_time` gives when that came, and `halt_sessions` the runner sessions that `flow resume` continues (`stop_time` for a flow of an older version). It holds the names of the mark `resuming` and of the log lines of a stop and a resume |
| `flowresume.py` | `flow resume` (`resume_flow`): the only code that opens a held flow (`flows.HELD_STATES`). It writes nothing when it refuses (`refusal`, `lost_branch`, `flowreopen.final_request`): a `done`, `pausing`, `stopping` or not held flow, a merged final request or a lost integration branch. Under the process lock of the conductor, `open_flow` writes in this order: `flow.json` (`mark`: `superseded` and `resuming`), `conductor.json` (`restore_record`: first the missing record of a rebuilt flow, `rebuild.write_record`; then the point before the stop, `running`, no superseded question, no old refusal), the decisions (`decideask.reask`) and the restart entries of `retry`, the times of each open question (`restart_times`), the watchdog, and then `flow.json` (`active`, `reopened`). `finish` makes the removed epic worktree again (`revive_epic`) and resumes each session of the mark one time (`control.resume_session`): it makes a removed worktree again (`steps.revive_worktree`), checks the folder and branch of the session (`folder_problem`) and reports each refusal; a busy session stays in the mark. A session that its story does not record (`step_error`) is a refused session with `new`, and it stays in the mark while its resume journal is open. `restart_nudges` starts the reminder process of each shown question again. Then `start` starts the conductor, and `drop_mark` removes an empty `resuming`. The conductor calls `settle` on each pass while the flow has the mark, and it runs no stage while a session is left. Each write repeats after a kill. `report` names the resumed and refused sessions, the changed worktrees, the refused changes and the stopped side tasks. It imports `changeapply`, `changecheck`, `changes`, `cleanwatch`, `common`, `conductheal`, `conductlaunch`, `conductprompt`, `conductrec`, `control`, `decide`, `decideask`, `decidelaunch`, `flowcmd`, `flowreopen`, `flows`, `guard`, `journal`, `qnudge`, `questions`, `rebuild`, `retry`, `sessions`, `side`, `simplestory`, `steps`, `watch` and `watchdogjob`; `cli` and `conductor` import it |
| `routerlog.py` | the agrouter pids of a session's runner process tree, and the lines of a shared agrouter log that belong to one session |
| `report.py` | the final report (`report_data`, which the command prints): sessions, steps, router selections, account switches, limit waits, the explanation (`reportmodel.shown`), the starts of the decision models and of the report model (`decision_starts`, from `decideroute.start_rows` and `reportmodel.start_rows`), the side tasks (`side`: fixed rows), the fields of `reportfacts`, the retry limits (`limits`, from `retry.rows`), Git (`flow_git`, with the commit count of `reportgit`); imports `reportfacts`, `reportgit` and `reportmodel` |
| `reportmodel.py` | the report step of the conductor ("The Report Model"): `step` is the last step before an end (one start for each end, False while the model runs), `watch` one look in each pass, `halt` and `around` the ends that take no text, `take` the result of the model, `correct` the later commits, `discard` the delete of the two files that are not clean, `begin_conductor` the same after a kill. `shown` and `start_rows` give the text and the start to the report. It keeps the field `explanation` of `flow.json`, and `flowdone` has the names that lower modules need. Its hidden command `_report_end` is for `endpass`. A failure gives a reason word and never raises; it imports `common`, `conductrec`, `decidecommand`, `decidelaunch`, `decidetries`, `endpass`, `epicstage`, `epicstory`, `flowdone`, `flows`, `reportgit`, `reportinput`, `reportlaunch`, `sessions`, `sessionstop` and `simplestory`; `flowend`, `simpleend`, `conductsimple`, `conductepicask`, `conductepicend`, `conductor`, `flowcmd`, `report` and `cli` import it |
| `reportinput.py` | the input and the output text of a report model: `build` makes the prompt from the records and from Git (the rules, the task, each merged story, the later commits of the epic branch and the diffs in equal shares, at most `LIMIT` characters), `redacted` puts a mark in place of each line that can hold a secret, `clean_answer` makes the answer safe for the report (no control character, secret, local path, heading, rule or open code block), `first_parents` gives the later commits; `InputError` says why there is no prompt; a diff goes through a temporary file, so only its start is in memory (`start_of`); it starts no model and writes no file of the flow; it imports `common`, `decidejob`, `epicmerge`, `finalpr`, `flows`, `ini`, `layout`, `reportgit`, `simpleexplain`, `simplestory`, `termtext`, `uncommitted` and `worktree`; only `reportmodel` imports it |
| `reportlaunch.py` | the launch of a report model with no tools: `new_start` gives the command, its identifier and its route, or the reason word of a refusal; `managed` looks for administrator settings, `environment` makes the environment, `enabled` reads the test-only switch; it imports `common`, `decidecommand`, `decideroute`, `hostenv`, `routing`, `timing`, `toolcheck` and `watchdogjob`; `reportmodel` and `supervisor/decision.py` import it |
| `reportgit.py` | the commit count of a flow for its final report: the record `report_git` of `flow.json` (`branch`, `base`, `commits`, `diffstat`, `t`). `save` writes it before the final request, before a removal, at each end and when `flow stop` ends; a failed read or a count of zero never replaces a saved count, a flow that another flow took over saves nothing (`steps.owner_problem`), and it never raises. `shown` gives the record of an ended flow (for an epic, Git when it counts more commits: the chat can push corrections to a `done` epic), else what Git says now, else the record. The base is the local branch or its copy of the remote, the one that leaves fewer commits. A count of zero against the remote copy says that the work is merged, and then the local base gives no count; imports `common`, `flows`, `place` and `steps`; `nearest` gives the ref of the base that counts; `report`, `flowclean`, `flowcmd`, `reportinput` and `reportmodel` import it |
| `reportfacts.py` | the facts of a flow for its final report, from records only (no host call): `result`; `pull_request` (the URL, `draft` and why, from `final` of flow.json, the publish record and the open problems); `no_request` (why a SIMPLE flow has no request: `branch`, `mode`, `reason` and `step`, from `no_request` of flow.json); `problems` (one row for each problem id with its newest state) and `owner_actions` (one line for each open action, each missing approval and the step of `no_request`); `conflicts` (from `progress.conflict` of each story record, also of the epic); `ci_retries` (each CI job with more than one try); `checks` (each check of a published commit, `CHECK_STATES`: `check_rows`), `checks_unread` (a SIMPLE flow), `final_unread` (no CI result permits the merge of the head of the final request, `final_commit`), `final_hold` (what its last read says against a merge), `final_merged` (a CI record says that the request is merged) and `required_left` (the required checks and approvals that a request with no merge still needs); `cleanup` (from `cleanfacts`, whose problems it adds to `problems`); `unreviewed` (`no_external_review`, from the session entries of the report); imports `ciwait`, `cleanfacts`, `conductrec`, `epicstory`, `flowdone`, `flows`, `retry` and `simplestory` |
| `control.py` | `stop` (it waits for an account switch, a watchdog restart or the resume of a batch of change requests that moves the session, then stops the session that goes on), `resume` (the `resume` journal, `RESUME_STEPS`; it keeps the story of the session, and its caller can give the account; `--by watchdog` gives exit code 75 for a busy lock and for a decision record that cannot be read now, `refuse_unreadable`), the stop of the runner that a lost supervisor left (`stop_orphan_runner`), the end of a lost session that a new start replaces (`end_replaced`), `_shim` |
| `cli.py` | the argparse parser and `main`; `publish` also cancels the open questions and runs the clean-up of a flow that it ended |
| `supervisor/__init__.py` | `Supervisor` (composed of the mixins below), `cmd_supervise` (`_supervise`) |
| `supervisor/core.py` | the registration (one supervisor per session: `register`), state and events, the runner process, the restart loop |
| `supervisor/failure.py` | the category of a failed attempt (`classify`), the restarts that count (`tries_used`) and the lost output reader (`lost_reader`, "The Lost Output Reader") |
| `supervisor/bus.py` | the chat of an agent environment (`add_chat`), the runner environment and its temp folder (`runner_env`, `remove_runner_folder`), and the bus thread: the requests of the outbox, the hook marks (`hook_marks` of `state.json`), the read marks, the digest, the file `new` and the last read at the end ("The Agents on the Bus"). `bus_pass` raises nothing |
| `supervisor/launch.py` | the folder and the command of the next attempt, also for a worktree run that goes on (`launch`), `ResumeBlocked` |
| `supervisor/scan.py` | the output reader (with `scanned_lines`; an error of it goes to `failure.py`), sections, plan and design review lines (`scan_review` selects them by the mode), the lines of a design session (`scan_design`: the epic path with `take_epic_file`, the result and end lines; `scan_draft_problems`: `draft-problems.md`; `scan_epic_problems`: `epic-problems`), model and router selections, the runner line of a session that is gone (`sessioncarry.log_not_found`); the reason `no_review` from the line `external review disabled, skipping...` of a run |
| `supervisor/limits.py` | rate-limit episodes; the wait after a limit exit (`wait_out_limit`: until a known reset, else a check each 15 minutes), the reset time from the output or the disk record of the CLI (`reset_ahead`), the end of a runner that waits in place too long (`end_waiting_runner`) and the `failed` end with `handled_by = agent` (`give_up_limit`); the Codex limit of an external review (`review_skip_reason`, `skip_limited_review`) |
| `supervisor/login.py` | the pause of a login that stopped working: the question or the own prompt, the status checks, the end of the pause (`login-restored`) |
| `supervisor/network.py` | the wait of a run whose CLI lost its network: the pauses, the tries, the progress that ends the wait (`network-restored`) |
| `supervisor/waits.py` | the end of a wait for a usage limit, a login or the network: the time of each first loss (`lost` in `state.json`), the signs that the work goes on, the limit `<kind>_wait`, the `failed` end and the problem record (class `usage`, `login`, `network` or `agent`) with its `solved` note |
| `supervisor/hang.py` | the end of an agent process that hangs (`check_agent`, with the answer of `agentproc`): the process alone after its session, or with each process below it when it gives no sign of work; the try with the category `hang`, the event `agent-ended`, and the runner exit that follows it (`exit_after_hang`, `go_on_after_hang`) |
| `supervisor/prompts.py` | prompts, the inbox, answers, deadlines (for a `queue_prompts` session, `queue: true`: a safety deadline of 3 x `runtime` that a queue question holds, and the supervisor decides an answer at it under the queue lock `questions.lock`, where `question add` checks that the prompt is open; it decides every answer at a deadline under the session lock `answer.lock`, where `answer`, `recommend`, `extend` and the queue delivery check the prompt and write, so a reply that one of them accepted is never replaced; under those locks it only puts the answer in the inbox, and it writes to the runner after it releases them), `describe_prompt`, `fallback_answer`; the runner receipt of a queue answer (`take_answer`, `deliver`); the plan and design drafts (`extract_draft`, `publish_draft`, `problems_file`), the review context of a plan or design review (`review_prompt`, `review_plan_file`), the answers that the driver always gives itself (`own_answer`: no to "Continue with plan implementation?", `Stop here` to "Start the first story now?") |
| `supervisor/pause.py` | the stop of a session for `flow pause`: the queued stop with the value `pause` (`queue_stop`), the stop at a wait (`runner_waits`, `pause_stop`) and what it keeps in `state.json` (`paused`, `held_prompt`, the login pause) |
| `supervisor/progress.py` | plan progress, task starts and ends (`task-done` only with its commit), `task-waiting`, `all-tasks-done`, heartbeats, stalls, commits; the phase line of a design session (`noun: design`); the overlap check (`check_overlap`): it finds the story of the session and calls `busfacts.refresh`, at most one time in `OVERLAP_S` (60 seconds), and with `force` at the end of an attempt |
| `supervisor/attention.py` | why the owner chat is needed (for a flow session no routine event), waking it (the flow's chat and one wake line per flow for a flow session), the line that waits for a pending wake-up (`left_to_wake_up`) or that the idle wake-up sends (`left_to_idle_wake`), the one line of a run that ended after the last wake line (`late_end`), lingering after the end, a later session of the same flow and step |
| `supervisor/survive.py` | the loss checks of a live run: lost state records (restore, else write them from memory) and a lost worktree (report, stop, no restart); `leave_worktree` |
| `supervisor/decision.py` | the one attempt of a decision model (`run_decide`): no restart loop and no prompt scan, the real state folder in its environment (`decide_env`), the inbox, the loss checks and the overlap check, the time limit `timeout_s`; `done` for exit code 0, else `failed` with fixed text (`exit code N`, `timeout`, `start failed`); the events `decision-start` and `decision-end`; the same for a report model (`run_report`): a new check of the administrator settings, an empty folder, the prompt on standard input, the answer in `answer.txt`, no error output in the log, and the delete of the two texts |
| `supervisor/restore.py` | the state that a new supervisor takes over from a lost one (restart counters, queued stop, limit wait, login pause, network wait, the time of each first loss, open prompt, the mark of the router warning, the epic path of a design session); a session that ended gives nothing; a restored session of a flow that is not held drops the queued stop of a pause or of its `flow stop` (`drop_old_stop`); the event of a watchdog restart; the queue check at the first prompt of the new runner |

`tests/test_autopilot_layout.py` keeps this layout: every package module has
600 lines or fewer, the entry file has 40 lines or fewer, every module parses
as Python 3.9, and every import is the standard library or the package. It also
compares the diagram and the table above with the modules and their imports.

# Story 9: Terminal setup and two model choices (Agrouter or fixed models)

## Overview

This story adds `autopilot setup` and its subcommands. They check the dependencies, and they write the repository configs: `.ralphex/config`, `.autopilot/config` and, for Agrouter, `.agrouter/config`. They also show `~/.config/autopilot/config`. The user picks the executor (Claude or Codex) and then one model choice:

1. Agrouter chooses the model for each step (recommended). It needs agrouter and a classifier key.
2. Fixed models, no Agrouter and no key. It needs no router and no key.

Choice 1 writes the routed configs with the existing router recipes and code. The commands install nothing. They list what is missing (the install command of agrouter and the classifier key). They never ask for a key, read a key aloud or print a key. The user puts the key into the global config with the existing key step. Choice 2 writes the fixed models of one data table, a `[decision]` model, and no router file.

The story also does these things:
- It adds a `[decision]` section to the autopilot config. The decision model start reads it when the repository uses no router. A routed repository ignores it.
- It checks that the selected Ralphex supports the needed commands. When it does not, the check prints the install or upgrade command.
- It switches the setup skill to the new commands, after the commands pass their tests.
- It corrects the text of story 9 and the decision log in the epic, because the owner decided that Agrouter is the recommended choice.

Answer to the open question of this story:

| # | Answer |
|---|---|
| 9 | The fixed models are the choice for a user who wants no Agrouter. One data file of the CLI holds them: `cli/autopilot_driver/data/fixed-models.json`. Claude executor: `plan_model = opus:high`, `design_model = opus:high`, `task_model = opus:medium`, `review_model = sonnet:medium`, and `[decision] claude_model = sonnet:medium`. The external review of the Claude executor runs on Codex, so the file also holds `codex_model = gpt-6.2-sol` and `codex_reasoning_effort = high` for it. Codex executor: `plan_model = gpt-6.2-sol:high`, `design_model = gpt-6.2-sol:high`, `task_model = gpt-6.2-sol:medium`, `review_model = gpt-6.2-sol:medium`, `codex_model = gpt-6.2-sol`, `codex_reasoning_effort = high` and `[decision] codex_model = gpt-6.2-sol:medium`. Reasons: Ralphex resolves a phase spec `model[:effort]` for Codex against `codex_model` and `codex_reasoning_effort`. A phase effort of `max` is dropped for Codex, so the table uses only `high` and `medium`. In the router catalog, `gpt-6.2-sol` is "the capable everyday choice", and `gpt-6.2-astra` costs four times as much. A test checks each name against its executor (`patterns.CLAUDE_FAMILY` and `patterns.CODEX_FAMILY`) and checks that `capabilities.spec_problems` finds no problem in a written config. A later change of a model name is a data change. The routed choice writes `:` in each phase key (the existing recipes), so it needs no table. |

Other decisions of this plan:

| Decision | Choice |
|---|---|
| Name of the choice | The option `--models agrouter\|fixed`. The word "agrouter" means choice 1, and "fixed" means choice 2. |
| No silent default | `setup repo` on a new repository (no `.ralphex/config`) without `--models` refuses (exit 2, error `models_needed`) and names both values. The same holds for the guide: it asks. |
| Existing repository | It keeps its present choice. A routed one stays routed, and a fixed one stays fixed. `setup repo` with no `--models` on it fills only missing keys (state `kept` for the rest). `--models` with the other value and no `--replace` refuses (error `choice_exists`, with the present choice). `--replace` is the only way to change the choice. It rewrites the model keys, the command keys and the executor keys only. Router files and a wrapper that exist stay in place. |
| Present choice | Read with `gate.router_needed` from the repository `.ralphex/config`. A repository with no `.ralphex/config` has none. |
| Missing agrouter or key | The routed write goes on as far as it can. It writes `.ralphex/config`, `.autopilot/config` and the wrapper. A file that needs agrouter to make its template (`.agrouter/config`) gets the state `pending`. The output lists `missing` and gives `alternative`, the exact command of choice 2. The command never changes to fixed models by itself. A run of the same command later (after the install) makes the pending file and keeps the rest. |
| Key | No command reads, asks for or prints a key. The check reads only `classifier.state` (`key_set` is a boolean). The routed output tells the user the existing key step: `autopilot classifier --provider <name>`, then edit the line that it names. |
| Classifier provider | `--classifier typesafe\|openai` for choice 1. Its default is `typesafe`, the recommended provider of the existing key step. The output shows the value. |
| Docs for routing | Choice 1 passes the agent instruction file (`AGENTS.md`, else `CLAUDE.md`) and `README.md` when they exist. The user changes the list later with `autopilot set-docs`. |
| Key names of `[decision]` | `claude_model` and `codex_model`, one for each host, with the value syntax `model[:effort]` of Ralphex. The route of a decision start uses the key of the host that launches it. A start for the other host finds no key and uses the host default. No other setting goes into the autopilot config. |
| Source of the route | A new route source `config` (beside `agrouter`, `default` and `rule`). A value of the wrong family gives the host default with source `rule` and a reason. |
| The skill and the bare command | The skill uses only the subcommands of the list below, always with `--json`. The bare `autopilot setup` is the guide for a person in a terminal. |
| One source of text | The labels and the "needs" sentence of both choices live in `setupmodels` and print through `setup models`. The guide and the skill show them from there. |

## The Setup Command List

This list is the one source of names and output. The skill and `driver.md` use it, and the contract test checks it. With `--json`, each command prints one JSON object and nothing else. Without it, the command prints short text. No output holds a key or a config value of a user file, except the model names that setup writes.

| Command | Does | Output fields (`--json`) |
|---|---|---|
| `autopilot setup` | The guide for a terminal. It runs `check`, asks the executor, then asks the model choice with both labels, shows what the choice writes, asks before it writes, runs `repo` and `user`, and prints the next step. For choice 1 it prints `missing` with the fix commands. When agrouter or the key stays missing, it says so and offers choice 2. It changes to choice 2 only after a yes. It needs a terminal on stdin: without one, it prints this list and exits 2 | none (text only) |
| `autopilot setup check [--executor claude\|codex] [--models agrouter\|fixed]` | Checks the dependencies and the state of the configs. It installs nothing. With `--models`, the router items count (`agrouter`) or do not count (`fixed`). Without it, the present choice of the repository counts, and a new repository has none | `ok`, `case` (`new`, `ready` or `problems`), `executor`, `models` (the choice, or null), `choices` (rows `{name, label, needs, ready, missing}`; `missing` rows are `{item, fix}`), `tools` (rows `{name, found, version, required, ok, fix}` for ralphex, git, gh, claude, codex and, for choice 1, agrouter), `ralphex` (`{path, version, plan_review, design, session_resume, review_resume, ok, fix}`), `configs` (rows `{path, scope, state}`), `items` (open required items of the gate for the choice, `{item, text, fix}`), `model_problems` |
| `autopilot setup models [--executor claude\|codex] [--models agrouter\|fixed]` | Prints the two choices and the values that each writes for one executor or for both | `choices` (rows `{name, label, needs}`), `executors` (`{claude: {agrouter: {phases}, fixed: {phases, decision, review}}, codex: {...}}`) |
| `autopilot setup repo --executor claude\|codex [--models agrouter\|fixed] [--classifier typesafe\|openai] [--replace]` | Writes the repository configs of the choice. Choice 2 writes no router file. `--classifier` applies to choice 1 only | `ok`, `executor`, `models`, `classifier` (or null), `changed`, `files` (rows `{path, state}` with state `created`, `updated`, `kept` or `pending`), `values` (the written model keys), `missing` (rows `{item, fix}`), `alternative` (the command line of the other choice when `missing` is not empty, else null), `note`. A refusal prints `ok: false` and `error` (`models_needed` or `choice_exists`) |
| `autopilot setup user [--init]` | Shows `~/.config/autopilot/config` and its layers. `--init` writes the commented template when the file is missing | `ok`, `path`, `exists`, `created`, `layers` (rows `{path, scope, exists}`) |

`ok` of `check` is true when `items` is empty and `ralphex.ok` is true. `ralphex.fix` and each `tools[].fix` hold the install or upgrade command from `tools.install_hint`, or null. The fix of the key row is the existing key step, not a command that reads a key.

## Context

- Files involved:
  - CLI: `cli/autopilot_driver/{cli,setupcli,setupcheck,tools,toolcheck,gate,capabilities,doctor,templates,configfile,ini,timing,decideroute,decide,routing,classifier,docsconfig,patterns,hostenv,resources}.py`
  - Plugin: `plugin/skills/autopilot-setup/SKILL.md`, `plugin/skills/autopilot-setup/references/{tool-check,repo-config,config-recipes,reconfigure,classifier-key,final-check,install,config-updates}.md`, `plugin/skills/autopilot/references/{driver,report}.md`, `plugin/README.md`
  - Tests: `tests/test_plugin_contract.py` (`CONTRACT`), `tests/test_autopilot_layout.py`, `tests/test_autopilot_setup.py`, `tests/test_autopilot_setupcheck.py`, `tests/test_autopilot_decide_route.py`, `tests/test_autopilot_resources.py`, `tests/autopilot_ready.py`, `tests/autopilot_route.py`, `tests/fixtures/agrouter-template.config`, `scripts/run_tests.py` (`INTEGRATION`)
  - Docs: `AGENTS.md`, `README.md`, `docs/designs/completed/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md` (Story 9, row 9 of the open questions, the decision log)
- New files: `cli/autopilot_driver/data/fixed-models.json`, `cli/autopilot_driver/{setupmodels,setupdeps,setupwrite,setupcmd}.py`, `tests/test_autopilot_setup_models.py` (unit: table checks), `tests/test_autopilot_setup_cmd.py` (unit: the commands), `tests/test_autopilot_setup_flow.py` (integration: real subprocesses, task 7)
- Related patterns:
  - `resources.read_text` reads each data file of the CLI. The driver reads no file of `plugin/`.
  - `templates.write_config_init(args, dest)` holds the template and merge logic of a config file. Task 4 extracts the part that does not need `args` into a function that takes the path, the tool, the merge flag and the force flag, and returns its result as a dict instead of calling `emit`. `setup repo` and `config-init` share it. The extraction keeps two behaviors: the backup of a merged partial file to `state_root()/config-backups` (mode 0700 folder, private file), and the refusal of a merge that holds a private key in a repository file. The write runs under `ini.config_lock(repo)` and uses `configfile.write_atomic`.
  - `templates.write_wrapper(args)` writes to the relative path `.ralphex/scripts`, uses the current folder and takes an argparse namespace. Task 5 extracts a function with the signature `install_wrapper_at(repo, docs, doc_dirs, windows, force)` that takes the repository path and returns a dict. `write_wrapper` and `setup repo` both call it.
  - The routed recipe exists today as text in `repo-config.md` and `config-recipes.md`, and as the commands `config-init`, `config-set`, `install-wrapper`, `set-docs` and `classifier`. Task 5 calls the code behind these commands (`templates`, `ini`, `docsconfig`, `classifier`, the helpers of `setupcli.write_provider`). It does not copy their logic. The keys of the recipe tables become constants in `setupwrite`, and the skill text then points to the command.
  - `gate.required_items`, `gate.router_needed` and `gate.setup_case` already decide the setup gate. `router_needed` returns true for a repository with no `.ralphex/config`, so a new repository shows the router items today. Task 3 adds a `routed` parameter to `gate.required_items` (and the helpers that it calls) so `check --models fixed` drops the router items, and `check --models agrouter` keeps them.
  - `hostenv.HOSTS` holds the model and effort flags of each host (`model_args`). No new module names a host variable.
- Dependencies: none new. Standard library only, Python 3.9 compatible.
- Not in this story: the plugin version (story 14), the install scripts and the release (stories 11 and 12), and the backlog item `20261208-autopilot-simplify-setup-checks`.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task fully before moving to the next.
- **CRITICAL: every task MUST include new/updated tests.**
- **CRITICAL: all tests must pass before starting next task.**
- **Test rule for every task**: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A test that runs the driver follows "Autopilot Test Isolation" in `AGENTS.md`: it imports `tests/autopilot_fence.py`, sets its own temporary `HOME`, config folders and state folder, and uses `tests/autopilot_ready.py` when it starts new work.
- Each new module goes into the Code Layout diagram and table in `plugin/skills/autopilot/references/driver.md` in the same task. A layout test checks it against the imports.
- After each task, run only the test files of the changed modules (`python3 -m unittest tests.test_<module>`), and `tests.test_autopilot_layout` when a module is new. Run the unit run (`python3 scripts/run_tests.py`) once, in the last verify task. Do not run `--all` or `--integration` locally.
- Side findings: fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/` with one index line in `docs/backlog/README.md`, and do not fix it.
- The skill calls no `setup` command before task 7 passes. Task 8 is the first task that edits the skill.
- Register a `setup` subcommand in the task that implements its handler. No task registers a subcommand with no handler, so `build_parser` and the contract and layout tests never meet a missing handler. A path that a later task fills in is a stub that fails clearly (exit 2, a text that names the task), and that task replaces the stub and its test.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.
- Never run a real `claude`, `codex`, `agrouter` or `ralphex`. Tests use fakes on `PATH`. No test or smoke command puts a real key anywhere.

## Implementation Steps

### Task 1: The fixed-model table and the two choices

**Files:**
- Create: `cli/autopilot_driver/data/fixed-models.json`, `cli/autopilot_driver/setupmodels.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (Code Layout), `tests/test_autopilot_resources.py`
- Create: `tests/test_autopilot_setup_models.py`

- [x] write `fixed-models.json` with the values of answer 9: for each executor `phases` (`plan_model`, `design_model`, `task_model`, `review_model`), `decision` (the value of the `[decision]` key) and `review` (`codex_model`, `codex_reasoning_effort`)
- [x] write `setupmodels.py` (layer: imports `resources`, `patterns`; no other driver module): `CHOICES = ('agrouter', 'fixed')`, the label and the one-sentence "needs" text of each choice (`1. Agrouter chooses the model for each step (recommended)`: needs agrouter and a classifier key; `2. Fixed models, no Agrouter and no key`: needs no router and no key), `table()`, `for_executor(executor)`, `belongs(executor, spec)` (the model part fits the family of the executor), `split_spec(spec)`
- [x] the loader fails with a clear error text when the file is missing or a model does not belong to its executor (a packaging error shows at once)
- [x] add the module to the Code Layout of `driver.md`; add the data file to the data list of `test_autopilot_resources.py`
- [x] the Codex name in the table (`gpt-6.2-sol`) is the one Codex name of the setup. Task 8 aligns the older example `gpt-6.1-sol:high` in `config-recipes.md` to it
- [x] tests: each name of the table belongs to its executor and to no other; each phase spec has an effort that Ralphex accepts for the executor (no phase `max` for Codex); `capabilities.spec_problems(executor, cfg)` finds no problem for a config that holds the table values; a table with a wrong-family name fails to load; the label of choice 1 says "recommended" and neither label says "advanced" or "opt-in"
- [x] run `tests.test_autopilot_setup_models`, `tests.test_autopilot_resources` and `tests.test_autopilot_layout` - must pass before task 2

### Task 2: `[decision]` in the autopilot config, and the decision model start reads it

**Files:**
- Modify: `cli/autopilot_driver/templates.py` (`autopilot_template`: the `[decision]` section and its header line), `cli/autopilot_driver/decideroute.py` (the new function `decision_spec` and the route), `cli/autopilot_driver/decide.py` (only if the route flags need it), `cli/autopilot_driver/doctor.py` (the issue text about `OBSOLETE_SECTIONS`)
- Modify: `tests/test_autopilot_decide_route.py`, `tests/test_autopilot_changes.py` (the `configchanges` tests), and the test file that covers the `doctor` issue text (find it with `grep -rn "no longer reads" tests`; if none exists, add the test to `tests/test_autopilot_setupcheck.py`)
- Modify: `plugin/skills/autopilot/references/driver.md` (decision model routing text, the Code Layout line of `decideroute` if its level changes, and the paragraph that says the response times are the only autopilot setting)

- [x] add a `[decision]` section to `autopilot_template` with both keys commented out and a short comment (value `model[:effort]`, one key for each host, the key of the host that launches the decision). Add no other key
- [x] put `decision_spec(repo, host)` in `decideroute`, the only module that calls it, and not in `setupmodels`. It reads `[decision]` through `timing.autopilot_config('decision', repo)` (global then repository file) and returns the spec for `<host>_model`, or None. `decideroute` gets two new imports: `timing` and `setupmodels` (for `belongs`). `setupmodels` stays at the low level of task 1 (`resources` and `patterns` only), so its statement in task 1 stays true. Check that the two imports make no cycle. Move the `decideroute` line of the Code Layout in `driver.md` to its real level in this task; `tests.test_autopilot_layout` checks it
- [x] in `decideroute.route_start`, for a repository with no router: when `decision_spec` gives a spec that fits the host, return a route with `source: config`, the model and the effort, and a reason that names the section only. Without a spec, or with a wrong-family spec (the reason says so), keep the old route `rule`. A route with a router is unchanged and ignores `[decision]`
- [x] keep `FLAG_VALUE` of `hostenv.model_args`: a value that is not a plain word adds no flag
- [x] check that `config` is handled where `source` is read (`start_rows`, the report text, the flow log note); add the value where a list of sources exists
- [x] the new section needs no change in `configchanges`: `configchanges.REQUIRED` holds only `removed` and `invalid`, so an old `.autopilot/config` with no `[decision]` makes no required change. Do not edit `configchanges.py`. Add a test in `tests/test_autopilot_changes.py` that proves it. Check that `[decision]` is not in `OBSOLETE_SECTIONS`, so `doctor` reports no issue for it
- [x] change the stale text that says that only the response times are configurable. Three places: the header line of `templates.autopilot_template` ("Only the response times are configurable: names, updates and wake are fixed."), the issue text in `doctor.py` ("only [timeouts] is configurable; names, updates and wake are fixed..."), and the paragraph of `driver.md` ("The response times (`[timeouts]`, `AUTOPILOT_TIMEOUTS`) are the only autopilot setting."). Each new text says that `[timeouts]` and `[decision]` are the two sections that autopilot reads, and that names, updates and wake stay fixed. `plugin/README.md` line 118 ("The config stays `[timeouts]` only") is a note of version 2.1.0: leave it as history. Search `README.md`, `plugin/README.md` and `plugin/skills/` for other current-state statements of "only [timeouts]" and change each one that is not history
- [x] tests (fake `claude` or `codex` on `PATH`, `AUTOPILOT_LAUNCH_METHOD=popen`, a temporary state folder, `tests/autopilot_route.py` only where the route is not tested): no router and `claude_model = sonnet:medium` gives `--model sonnet --effort medium` in the command; the same for Codex with `-m gpt-6.2-sol -c model_reasoning_effort="medium"`; no section keeps the host default (source `rule`); a wrong-family value gives the host default; a global value is used and the repository value wins; a routed repository ignores `[decision]` and still calls the fake agrouter; an old config with no `[decision]` raises no required item and no open change; `doctor` gives no issue for a `[decision]` section and its issue text names both sections
- [x] run `tests.test_autopilot_decide_route`, `tests.test_autopilot_decide`, `tests.test_autopilot_setupcheck`, `tests.test_autopilot_changes` and `tests.test_autopilot_layout` - must pass before task 3

### Task 3: `autopilot setup check` and the Ralphex capability check

**Files:**
- Create: `cli/autopilot_driver/setupdeps.py`, `cli/autopilot_driver/setupcmd.py` (the parser and handler of `check` only; `models`, `user` and `repo` come in tasks 4 and 5, the bare guide in task 6)
- Modify: `cli/autopilot_driver/gate.py` (the `routed` parameter of `required_items` and the helpers that need it), `cli/autopilot_driver/cli.py` (call `setupcmd.add_parsers`), `plugin/skills/autopilot/references/driver.md` (Code Layout, command table)
- Create: `tests/test_autopilot_setup_cmd.py`
- Modify: `tests/test_autopilot_gate.py` (the new parameter)

- [x] add `routed=None` to `gate.required_items` (and to `repo_config_states` and the helpers that decide the router items). `None` keeps today's rule. `True` and `False` force it. No other caller changes
- [x] `setupdeps.check(repo, executor, models)` builds the `check` output of "The Setup Command List". It reuses `tools.report`, `tools.install_hint`, `gate.required_items`, `gate.setup_case`, `gate.repo_config_states`, `capabilities.runner_has_plan_review`, `runner_has_design`, `review_resume`, `resumematch.session_resume`, `classifier.state` and `capabilities.spec_problems`. It does not copy a rule of the gate
- [x] `models` is the value of `--models`, else the present choice of the repository (`gate.router_needed` with an existing `.ralphex/config`), else null. With null, `items` follow the shared dependencies only, and `choices` still show what each choice lacks
- [x] the source of `case`: `check` calls `gate.setup_case(required, configured, problems)` with `required` = the result of `gate.required_items(repo, routed=...)`, `configured` = whether a runner config or the global router config exists (the same test that `gate` and `setup-check` use for it: reuse that helper, or read how `setup_case` is called today and make one shared helper if the test is inline), and `problems` = the non-blocking issues that `setupcheck` already finds (reuse its issue list; do not write a second list). `case` is `new` for a repository with no config, so a new repository shows `new` for both choices. A test covers `new`, `problems` and `ready`
- [x] `choices[].ready` and `missing`: choice 1 lacks the agrouter install (`tools.install_hint`) and the classifier key (`classifier.state`, boolean only); choice 2 lacks nothing on the model side
- [x] define "the needed commands" of Ralphex in one constant list in `setupdeps`: plan review and session resume are required (`ralphex.ok` false without them); the design command is advice for an epic and does not change `ok`. A failed check puts the upgrade command in `ralphex.fix`
- [x] `setupcmd.add_parsers(sub)` registers `setup` with the one subcommand `check` in this task. Each later task adds its own subcommand to the same function with its handler (`models`, `user` and `repo` in task 4, the guide in task 6). A bare `setup` in this task runs a stub that prints "the guide comes in task 6 of this plan; use a subcommand" and exits 2 (a clear failure, no missing handler); task 6 replaces the stub. Add `--json` and the options of the list that `check` uses. `--models` takes `agrouter` or `fixed` (from `setupmodels.CHOICES`). Add the `setup check` row to the command table of `driver.md` and the `CONTRACT` entry of `tests/test_plugin_contract.py` only when a document of `plugin/` uses it (task 8); the layout test for the table row passes in this task
- [x] tests with fake `ralphex.windows`, `git`, `gh`, `claude` and `codex` on a `PATH` of a temporary folder: ralphex version below the plan review minimum, inside the range and above it (the fix text appears only for the first); a missing git, gh and agent each give their fix; a new repository with `--models fixed` has no `agrouter` and no `classifier_key` item; the same repository with `--models agrouter` lists both with their fixes; with no `--models` it shows `models: null` and both `choices`; a routed fixture repository gives `models: agrouter` and a fixed fixture gives `models: fixed` with no option; no output holds a key (a fake key in the environment never appears)
- [x] run `tests.test_autopilot_setup_cmd`, `tests.test_autopilot_gate`, `tests.test_autopilot_tools`, `tests.test_autopilot_setupcheck` and `tests.test_autopilot_layout` - must pass before task 4

### Task 4: `setup models`, `setup user`, the choice rules, and `setup repo` for fixed models

**Files:**
- Create: `cli/autopilot_driver/setupwrite.py`
- Modify: `cli/autopilot_driver/setupcmd.py` (register `models`, `user` and `repo` with their handlers), `cli/autopilot_driver/templates.py` (extract the file write of `write_config_init` into a function that takes the path, the tool, the merge flag and the force flag and returns a dict; `write_config_init` calls it and emits the dict), `plugin/skills/autopilot/references/driver.md` (Code Layout, command table)
- Modify: `tests/test_autopilot_setup_cmd.py`

- [x] extract the write of `templates.write_config_init` as the Related patterns list says, and keep both of its safety behaviors: the backup of a merged partial file to `state_root()/config-backups`, and the refusal of a merge that holds a private key in a repository file. The existing `config-init` tests must pass unchanged
- [x] register `models`, `user` and `repo` in `setupcmd.add_parsers`, each with its handler, and add their rows to the command table of `driver.md`. `repo --models agrouter` calls a stub of `setupwrite.write_repo` that exits 2 with "choice 1 comes in task 5 of this plan"; task 5 replaces the stub and its test
- [x] `setup models` prints the choices and the values of each executor in the shape of the list (choice 1 shows `:` for each phase key)
- [x] `setupwrite.write_repo(repo, executor, models, classifier, replace)`: refuses a non-Git folder with a clear text. It applies the choice rules of "Other decisions": a new repository without `--models` refuses with `models_needed` and names both values; an existing repository keeps its choice; the other value without `--replace` refuses with `choice_exists`; `--replace` is the only way to change the choice
- [x] fixed write: it makes `.ralphex/config` and `.autopilot/config` from the full commented templates (a partial file is merged and keeps its values, as `config-init --merge`) and sets the keys of the fixed recipe: `claude_command = claude`, `claude_args = --dangerously-skip-permissions --output-format stream-json --verbose`, `codex_command = codex`, `wait_on_limit = 15m`, the four phase keys, `codex_model` and `codex_reasoning_effort`; for Claude also `codex_sandbox = read-only` and `external_review_tool = codex`; for Codex also `executor = codex`, `pass_claude_md = true`, `codex_sandbox = danger-full-access` and `codex_timeout_ms = 3600000`. It writes `[decision] <host>_model` in `.autopilot/config`. It writes no `.agrouter` file, no wrapper and no key
- [x] each key that already has an active value stays (state `kept`), unless `--replace` is set. `--replace` rewrites the model keys, the command keys and the executor keys only. Write under `ini.config_lock`, with `configfile.write_atomic`, and a `--comment` line above each key that setup sets
- [x] after the write, run `capabilities.spec_problems` on the result. A problem is an error (exit 1, `ok: false`)
- [x] `setup user`: shows the path from `timing.global_autopilot_config()` and the layers. `--init` writes the commented template when the file is missing (a file in the home folder, not in a repository). It never overwrites a file
- [x] every test that merges a partial file sets its own temporary `AUTOPILOT_STATE_DIR` (a `mktemp -d` folder), because the merge writes a backup to `state_root()/config-backups`. A test checks that the backup exists there and that the live state folder is not touched
- [x] tests for each executor in a new Git repository (a `mktemp -d` folder, temporary `HOME`): the fixed files appear with the table values; a second run keeps every value (`changed: false`); `--replace` changes only the model, command and executor keys and keeps another value that the test set; a partial file keeps its values; a new repository without `--models` refuses with `models_needed` and writes nothing; a fixed repository refuses `--models agrouter` without `--replace`; a global `plan_model = opus:high` does not leak, because all four phase keys are written locally; `setup user --init` creates the file once and never overwrites it; the command refuses a merge of a repository file that holds a secret key (and writes nothing); the stub for `--models agrouter` exits 2 with its text
- [x] run `tests.test_autopilot_setup_cmd`, `tests.test_autopilot_setup`, `tests.test_autopilot_mirror` and `tests.test_autopilot_layout` - must pass before task 5

### Task 5: `setup repo` for Agrouter (choice 1)

**Files:**
- Modify: `cli/autopilot_driver/setupwrite.py` (replace the task 4 stub), `cli/autopilot_driver/setupcmd.py`, `cli/autopilot_driver/templates.py` (the path-based `install_wrapper_at(repo, docs, doc_dirs, windows, force)` of "Related patterns"; `write_wrapper(args)` becomes a thin caller) and `cli/autopilot_driver/docsconfig.py` (only to expose the code that `set-docs` uses as a function of a repository path, so there is one copy), `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_setup_cmd.py`

- [x] extract `templates.install_wrapper_at(repo, docs, doc_dirs, windows, force)`: it writes below `repo/.ralphex/scripts`, never below the current folder, and returns the written files and the `codex_command` path. `write_wrapper(args)` keeps its output and its refusal of an existing file without `--force`. The existing wrapper tests pass unchanged. A new test runs `setup repo` from another working folder (not the repository) and checks that the wrapper lands in the repository and that nothing is written in the working folder
- [x] routed write for each executor, from the recipes in `config-recipes.md`: `.ralphex/config` gets `claude_command = agrouter`, `claude_args = exec claude --doc=<doc> ... -- --dangerously-skip-permissions --output-format stream-json --verbose`, `:` in the four phase keys, `codex_command` = the wrapper path, empty `codex_model` and `codex_reasoning_effort`, `wait_on_limit = 15m`, the Codex limit patterns of the recipe and the sandbox keys of the executor (Claude: `read-only` and `external_review_tool = codex`; Codex: `executor = codex`, `pass_claude_md = true`, `danger-full-access`, `codex_timeout_ms = 3600000`). Keys shared with the fixed recipe are written by the same function
- [x] reuse the existing code: the router template through the extracted `config-init` write of task 4, the wrapper through `install_wrapper_at` (with the docs list and the Windows pair), the doc list through the path-based `set-docs` function, and the `.agrouter/config` keys of the recipe (`classifier_provider` from `--classifier`, the Codex `error_prefix`, and the long context keys with the typesafe classifier). No recipe logic is written twice
- [x] when agrouter is not installed, write `.ralphex/config`, `.autopilot/config` and the wrapper, give `.agrouter/config` the state `pending`, and fill `missing` with the install command (`tools.install_hint`) and the key step. When the key is not set, add the key row only (`classifier.state`, boolean). Set `alternative` to the exact command of choice 2: `autopilot setup repo --executor <executor> --models fixed --replace`. Exit code 0. Never change to fixed models by itself
- [x] write no global file and no key line. The key row of `missing` names the existing step (`autopilot classifier --provider <name>`, then the edit of the line that it names)
- [x] a second run (after the install) makes the pending file and keeps every other value
- [x] tests for each executor, with a fake agrouter (the one that `tests/test_autopilot_setup.py` uses, which prints the fixture template): the routed files appear; the keys equal the recipe; the doc list holds the files that exist; `[decision]` is not written; with agrouter missing, `.agrouter/config` is `pending`, `missing` has the install command and the key row, `alternative` is the fixed command, and a run after adding the fake agrouter makes the file; a routed repository refuses `--models fixed` without `--replace` (`choice_exists`), and `--replace` changes it to fixed and leaves its `.agrouter/config` and wrapper in place; no output or file holds a fake key from the environment
- [x] run `tests.test_autopilot_setup_cmd`, `tests.test_autopilot_setup`, `tests.test_autopilot_wrapper` and `tests.test_autopilot_layout` - must pass before task 6

### Task 6: The terminal guide (`autopilot setup` with no subcommand)

**Files:**
- Modify: `cli/autopilot_driver/setupcmd.py` (replace the stub of the bare `setup` from task 3 with the guide)
- Modify: `tests/test_autopilot_setup_cmd.py` (replace the test of the stub)

- [x] the guide runs `check` and prints the open items with their fix commands. It asks the executor (`claude` is the default). It then asks one model question with both labels and their "needs" sentences from `setupmodels`: "1. Agrouter chooses the model for each step (recommended)" and "2. Fixed models, no Agrouter and no key". The guide never says "advanced" or "opt-in"
- [x] it shows what the choice writes, and asks "write the configs?" (anything but yes writes nothing). On yes, it calls `setupwrite.write_repo` and shows the result, then the state of `setup user` and the next command (`autopilot flow start ...`)
- [x] choice 1 with `missing` rows: the guide prints each fix, says what is missing, and offers choice 2. It calls the fixed write with `--replace` behavior only after a yes. Without a yes it ends and says how to continue
- [x] on an existing repository, the guide says the present choice and offers no change, except through an explicit question that names `--replace`
- [x] the guide reads its answers from stdin lines, so a test can drive it. It refuses to start when stdin is not a terminal: it prints "The Setup Command List" and exits 2 (`sys.stdin.isatty()` with one patch point). It never asks for a key
- [x] tests: a scripted run for each executor and each choice writes the same files as `setup repo`; an answer of no writes nothing; choice 1 with a missing agrouter prints the missing list, a "no" to the offer leaves no fixed file, and a "yes" writes the fixed models with the change of choice; a non-terminal stdin prints the list and exits 2; an existing routed repository is not changed without the explicit answer
- [x] run `tests.test_autopilot_setup_cmd` - must pass before task 7

### Task 7: The done-when tests: both executors, both choices, and the routed fixture

**Files:**
- Create: `tests/test_autopilot_setup_flow.py` (a new file: `tests/test_autopilot_setup_models.py` stays a unit file with the table checks of task 1, and `scripts/run_tests.py` never splits a file between the unit and integration sets)
- Modify: `scripts/run_tests.py` (add `tests/test_autopilot_setup_flow.py` to `INTEGRATION` with its reason: the tests start real subprocesses of the driver with fake CLIs for `flow start` and a decision start)
- Import `tests/autopilot_fence.py` first in the new file, as every autopilot test module does

- [x] one test class runs in a new Git repository for each executor (Claude and Codex) with fixed models. Its `PATH` has placeholders for `ralphex.windows`, `git`, the executor CLI and `gh`, and has no `agrouter`. It sets no classifier key (no `AGROUTER_CLASSIFIER_API_KEY`, an empty `AGROUTER_CONFIG_DIR`) and the isolation variables of `AGENTS.md` and `autopilot_ready.NO_SANDBOX_CHECK`
- [x] the test runs `setup repo --executor X --models fixed`, then checks: each model name of `.ralphex/config` and `[decision]` belongs to its executor (family check), `capabilities.spec_problems` is empty, `doctor` shows `cli_config.uses_router` false, and `gate.required_items(repo)` is empty (no `agrouter` and no `classifier_key` item)
- [x] the test then runs a real `flow start --task` in a subprocess with its own temporary state folder, and checks that it passes the setup gate and makes a flow (no conductor: start without `--kind`, as `AGENTS.md` says)
- [x] a decision start for each executor in that repository gets the model of `[decision]` (a fake CLI on `PATH` records its argv)
- [x] a second class runs choice 1 for each executor with a fake agrouter and a fake key from the environment: `setup repo --models agrouter` writes the routed files, `gate.required_items(repo)` is empty, and a decision start asks the fake agrouter and ignores `[decision]`. Without the fake agrouter, `check --models agrouter` lists the install fix and the key step, and the files that the gate needs stay open until the second run
- [x] a routed fixture repository (placeholder `agrouter`, fake key, `.agrouter/config`, `claude_command = agrouter`) still passes `gate.required_items`; `setup check` shows `models: agrouter`; `setup repo` with no `--models` leaves it as it is
- [x] run `tests.test_autopilot_setup_flow` (it is an integration file: run it alone with `python3 -m unittest tests.test_autopilot_setup_flow`, not through `--integration`), and the setup, gate and decide test files - must pass before task 8. Check that `python3 scripts/run_tests.py` (the unit run) does not pick up the new file

### Task 8: The setup skill uses the commands

**Files:**
- Modify: `plugin/skills/autopilot-setup/SKILL.md`, `plugin/skills/autopilot-setup/references/{tool-check,repo-config,config-recipes,reconfigure,classifier-key,final-check,config-updates}.md`
- Modify: `tests/test_plugin_contract.py` (`CONTRACT`), `tests/test_plugin_calls_cli.py` or `tests/test_autopilot_layout.py` (the skill text checks)

- [x] `SKILL.md`: the first check is `AP setup check --json` (Stage 1). Stage 2 asks the executor, then asks the one model question with the two labels and the "needs" sentences that `AP setup models --json` prints. Choice 1 is "(Recommended)". Neither label says "advanced" or "opt-in". Stage 3 installs what `check --models <choice>` lists (commands from `fix`, each after a yes). Stage 4 runs `AP setup repo --executor <answer> --models <choice>` and, for choice 1, `--classifier <answer>` after the existing classifier question (TypeSafe is recommended; the "No router" answer of that question is gone, because choice 2 is that answer now). Choice 1 then follows the existing key step with the `missing` rows of the output. Stage 7 runs `AP setup-check` as before. The case table, the argument picks and Reconfigure Mode follow these stages
- [x] when choice 1 has no agrouter or no key and the user does not fix it, the skill says what is missing and offers choice 2 with the `alternative` command. It runs that command only after an answer. It never changes the choice by itself. It never asks for a key in chat and never prints one
- [x] keep the install and upgrade step that story 8 wrote (`install.md` and the finder rules) unchanged
- [x] `repo-config.md`: the choice question and the two writes call `AP setup repo`; the routed questions stay for the docs and review steps of choice 1; the "No Router" section becomes the text of choice 2 and points to `AP setup repo --models fixed`. `reconfigure.md`: "change the models" and "switch to the Codex executor" use `AP setup repo --executor X --models <present choice> --replace`; a change of the choice names both choices and needs `--replace`. `tool-check.md` and `final-check.md`: read the rows of `setup check`
- [x] `config-recipes.md` and `classifier-key.md`: say that the routed recipes are choice 1 and that the command writes them; do not change the recipe content, with one exception: the Codex example `gpt-6.1-sol:high` in "Variant: Pinned or Fixed Models" (about line 203 of `config-recipes.md`) becomes `gpt-6.2-sol:high`, the Codex name of `data/fixed-models.json`, so the skill shows one Codex model name. Add a sentence that the fixed models of `AP setup models` are the same kind of spec. A test greps the skill documents for `gpt-6.1-sol` and finds none (check `grep -rn "gpt-6\.1" plugin/` for other uses first; a use in a catalog example of the router stays only when the text says it is an example)
- [x] every `AP setup ...` use of the skill appears in "The Setup Command List", with no other option. Add a `CONTRACT` entry for each command and option (`run` entries use a temporary repository; none needs a real runner, model, key or login). Include `--models`, `--classifier` and `--replace`
- [x] a test checks that the set of `AP setup <sub>` words in `plugin/` documents equals the subcommands that the parser registers (except the bare guide, which no skill uses), and that no skill document calls Agrouter "advanced" or "opt-in", or tells the user to give a key to the chat
- [x] make `SKILL.md` lean. It has 2,057 words today, above the 1,500 to 2,000 limit of `AGENTS.md`, and this task adds the model question and the new stage commands. The target is at most 1,950 words (`len(text.split())` of the whole file). Move this text to `references/`, and leave a one-line pointer in `SKILL.md` for each move: (a) the bullets after the case table of Stage 1 and the state-table paragraph (about 190 words) go to `references/tool-check.md` under a new heading "Reading the Check Result"; (b) the body of "Reconfigure Mode" (68 words) is already in `references/reconfigure.md`, so keep only its first sentence and the pointer; (c) the install detail of Stage 3 (about 90 of its 150 words) goes to `references/install.md` or `references/tool-check.md`, whichever already holds the same topic; (d) cut the part of "Paths" that repeats a rule of `references/install.md`. Add no new `.md` file. If a new `.md` is unavoidable, add it to `GUARDED` in `tests/test_autopilot_layout.py` as `AGENTS.md` says
- [x] add a layout test (`tests/test_autopilot_layout.py`) that counts `len(text.split())` of `plugin/skills/autopilot-setup/SKILL.md` and fails when it is above 2,000 or below 1,500
- [x] keep the style rules of `AGENTS.md` (third person in the description, imperative body, no second person); run `python3 scripts/validate_plugins.py`
- [x] run `tests.test_plugin_contract`, `tests.test_plugin_calls_cli`, `tests.test_autopilot_layout`, `tests.test_autopilot_setup` and `tests.test_validate_plugins` - must pass before task 9

### Task 9: Verify acceptance criteria

- [x] check each "Done when" point of the story against `tests/test_autopilot_setup_flow.py` (the setup, the flow start and the routed fixture) and `tests/test_autopilot_setup_models.py` (the model names of the table): a setup for each executor and each choice, the fixed model names belong to their executor, a flow start passes the gate with no agrouter and no key, and the routed fixture still passes
- [x] run the unit run: `python3 scripts/run_tests.py`
- [x] run `python3 scripts/validate_plugins.py`
- [x] run the layout, contract, resources and `test_agents_md` files again alone, and each new test file alone (`python3 -m unittest tests.test_autopilot_setup_cmd tests.test_autopilot_setup_models tests.test_autopilot_setup_flow`)
- [x] run a smoke test in a `mktemp -d` repository with the isolation variables (`HOME`, `USERPROFILE`, `CODEX_HOME`, `AGROUTER_CONFIG_DIR`, `RALPHEX_CONFIG_DIR`, `AUTOPILOT_CONFIG`, `AUTOPILOT_STATE_DIR`, `AUTOPILOT_MIRROR_FENCE`, `AUTOPILOT_WATCHDOG=off`, `AUTOPILOT_NET_CHECK=on`, `AUTOPILOT_WAKE=off`, and no `ORCA_*`): `autopilot setup check --json`, `setup models`, `setup repo --executor codex --models fixed`, `setup user`. Do not run `setup-check --routing`
- [x] run `python3 scripts/trace_home_reads.py` once, because the story adds a config reader and a config writer

### Task 10: Update documentation

- [x] `driver.md`: the command table gets "The Setup Command List" (names, options, output fields, the two choices and the error names), the `[decision]` section and the route source `config`, and the new modules in the Code Layout
- [x] `AGENTS.md`: add one rule under "Large Helper Scripts" for the new modules (the fixed models live only in `data/fixed-models.json`; the routed recipe keys live in `setupwrite`; a new executor or model is a data change; no setup command reads or prints a key). Add the `setup` test files to the layout list if it names test files
- [x] `README.md` and `plugin/README.md`: describe Agrouter as the recommended path (it needs agrouter and a classifier key) and the fixed models as the path with no Agrouter and no key
- [x] the epic: correct the text of Story 9 (the bullet about a new setup, the `[decision]` bullet and the "Done when" line, so they name both choices and keep the routed fixture check), write the answer to question 9 in row 9 of the open questions table, and correct the row "Fixed models are the default of a new setup. Agrouter stays opt-in" of the decision log: Agrouter is the recommended choice, the fixed models are the alternative, decided by the owner
- [x] run `tests.test_agents_md`, `tests.test_autopilot_layout` and `tests.test_backlog_items`
- [x] move this plan to `docs/plans/completed/`

## Post-Completion

These items need a person and a real machine. Do not automate them.

- Run `autopilot setup` once in a real terminal, with the real Claude CLI, and check that the guide reads well and that both choices work.
- Check that the installed Codex CLI accepts `gpt-6.2-sol` as `codex_model` and in a phase spec. This costs money, so do it by hand with `codex exec -m gpt-6.2-sol "say ok"`. If the name is not valid, change only `data/fixed-models.json`.
- After the CLI release, check the setup skill in Claude Code and in Codex on a clean repository, for both choices.

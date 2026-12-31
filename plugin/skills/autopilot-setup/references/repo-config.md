# Repository Config (Setup Stage 4)

The questions and the write steps for the repository configs.

```
ask the questions ─► AP setup repo ─► changes by hand? ─► check ─► commit? ─► docs folders
```
**Note:** `SKILL.md` holds the summary of Stages 2 and 4. "Interaction Rules"
there apply to every question below. `AP` is the driver ("Paths" in
`SKILL.md`). The command `AP setup repo` writes the configs.

The questions cover the executor, the model choice, pinned or fixed phases,
inherited globals, routing docs, reviews by the other model, limit waits and
publish.

Skip with a note when not inside a git repository. The target is the
"Reference Layout" in `config-recipes.md`. When `.ralphex/config` already
exists, prefer reconfigure mode; in a full `repo` pass, offer each current
value (from `AP config-summary`) as the "keep" option. Ask the questions in
order. After choice 2 in Stage 2, follow "Choice 2: Fixed Models" below: it
skips some of them.

## Questions

1. **Executor** — picks the recipe ("Reference Layout" in
   `config-recipes.md`):
   - **Claude setup**: Claude Code plans and executes through agrouter,
     Codex does the external review (Recommended when both are usable);
   - **Codex setup**: Codex plans and executes every phase through the
     wrapper and agrouter, no external review (Recommended when only Codex
     is usable, or the user prefers Codex). Skip Claude plan review when
     Claude is unavailable; regular Codex code reviews still run.
   Offer only usable CLIs: `reviews.claude` for the Claude setup,
   `reviews.codex_executor` (Codex for the work) for the Codex setup.
   `reviews.codex` is only for reviews. When neither setup is usable, offer
   login or installation before continuing.
   An existing `executor` line is the current
   choice. The runner plans and executes through these two protocols whatever agent
   runs this skill ("The Work Itself" in `../../autopilot/references/hosts.md`).
   For the Codex setup, run the Codex checks from the recipe now (version,
   `codex login status`, the `~/.codex/AGENTS.md` link offer).
2. **Model choice** — the one question of Stage 2. Show the `label` and the
   `needs` sentence of each row of `AP setup models --json`:
   - 1. Agrouter chooses the model for each step (Recommended): full routing.
     The command writes `:` in each phase key. Pin or fix one phase later
     ("Variant: Pinned or Fixed Models" in `config-recipes.md`);
   - 2. Fixed models, no Agrouter and no key. The command writes the models
     of `AP setup models` for the executor. Continue with "Choice 2: Fixed
     Models" below.
   An existing repository keeps its choice. A change of the choice needs
   `--replace` and a yes ("Change the Choice" in `reconfigure.md`).
3. For a pinned or fixed phase of choice 1, run `AP catalog` and offer only
   the executor's models (`claude` or `codex` entries) for each phase (plan,
   design, task, review) and, for a fixed phase, the effort from that
   model's catalog `efforts` (Codex models may list `max`/`ultra`; a phase
   spec may use `ultra`, but `max` only works as `codex_reasoning_effort`).
   Offer sensible pairs first: for Claude `opus:high` / `opus:medium` /
   `sonnet:medium`; for Codex the strongest catalog model at `high` for
   planning and the everyday one at `medium` for tasks and reviews. Write the
   pick after `AP setup repo` with `config-set` (write step 2).
4. **Inherited globals**: when `doctor` shows a model key pinned by the
   global runner config (often `plan_model` or `design_model`), ask whether this
   repository inherits it or follows the chosen mode. A design session uses
   `design_model`, then `plan_model`.
5. **Project docs for routing** (choice 1, "Choosing Docs"): `AP setup repo`
   passes the agent instruction file (`AGENTS.md`, else `CLAUDE.md`) and
   `README.md` when they exist. List also the architecture/design folders
   that exist; ask which to add (multi-select). Folders stay folders: the
   wrapper globs them. Write the full list with `AP set-docs`.
6. **Reviews by the other model** — read `reviews` from `AP doctor --json`
   first and say what is possible for both CLIs (installed, logged in,
   disabled, or unavailable with the reason) per
   `../../autopilot/references/reviews.md`:
   - **External code review** (Claude setup only; the Codex setup skips
     it): Codex through the router (Recommended when `codex.usable`) or
     none. When Codex is configured but not usable, explain that runs skip
     it automatically, and offer to fix it (install, `codex login`) or set
     `none`.
   - **Plan review**: nothing to configure. Ralphex (v1.7.0-windows.4 or
     newer) reviews the plan read-only and asks which reviewer to use.
     Autopilot relays the question and recommends External reviewer (Same
     agent when ralphex does not offer it); the user picks another in the
     chat. Say this in one line. When `cli.plan_review` is false, upgrade
     ralphex.windows first.
7. **Wait on limits**: wait 15 minutes and retry (Recommended) or stop.
8. **Publish**: nothing to configure. A run always pushes its branch and
   opens a pull request into the branch it started from; the user changes
   that in the chat during a flow. Say what the pull request needs: `gh`
   (GitHub) or `glab` (GitLab) installed and logged in (`gh auth status`);
   without it, runs push only. In an epic, the driver also cancels and starts
   a CI job that gets no runner, so the login needs the right to do that (a
   fine-grained GitHub token: Actions, read and write).

## The Session Resume

Show what `AP doctor --json` says about the session resume two times:
before the first write and after the last one (write step 7).

| Field | Show |
|---|---|
| `cli.session_resume` | `yes`, `no` (offer the ralphex.windows upgrade) or `unknown` |
| `warnings` | each line: it names what breaks the resume, or a secret file that others can read |
| `notes` | each line: to know, with nothing to change |

Neither list blocks setup. "Settings for the Session Resume" in
`config-recipes.md` gives the reasons.

## Write the Files

Write the files with one command, also when a global config already has the
values: teammates and CI may have no global config.

```
AP setup repo --executor <claude|codex> --models fixed --json
AP setup repo --executor <claude|codex> --models agrouter --classifier <typesafe|openai> --json
```

The first line is choice 2, and the second is choice 1. The command needs a Git
repository and installs nothing. It writes no global file and no key. Show
`files` (`created`, `updated`, `kept` or `pending`), `values`, `missing`
and `note` to the user.

| Output | Action |
|---|---|
| `error: models_needed` | a new repository needs `--models`: ask the model question |
| `error: choice_exists` | the repository has the other choice: use `--replace` only after a yes ("Change the Choice" in `reconfigure.md`) |
| `error: executor_exists` | the repository has the other executor: use `--replace` only after a yes |
| `ok: false` with `model_problems` | a model does not fit the executor: show each line and fix the key |
| `missing` not empty | choice 1 lacks agrouter or the key: `.agrouter/config` is `pending`. Show each `fix`, do Stages 3 and 5, then run the same command again. It makes the pending file and keeps the other values |
| `alternative` not null | the command line of choice 2. Offer it, and run it only after a yes |

The command writes these files:

| Choice | Files |
|---|---|
| 1 | `.ralphex/config` (`claude_command = agrouter`, `:` in the four phase keys), `.autopilot/config`, `.agrouter/config` (the provider, the Codex quota prefix and, with TypeSafe, the "Long Context" keys), the Codex wrapper and the docs list |
| 2 | `.ralphex/config` (the four phase keys and the commands, with fixed values) and `.autopilot/config` (`[decision]`). No `.agrouter/config` and no wrapper |

A partial file is merged and keeps its values. Each key with a value stays
(`kept`) unless `--replace` is set. The four phase keys are always local, so
a global `opus:high` cannot leak under the Codex executor. After the
command, change only what the user picked:

1. Run `AP set-docs --docs <files> --doc-dirs <folders>` for the full docs
   list of question 5.
2. Set a pinned or fixed phase of question 3 with
   `AP config-set .ralphex/config <key> --value <v> --comment "<why>"`.
3. Set `[cli.<name>] enabled = false` in `.agrouter/config` for a missing or
   unwanted CLI (`AP config-set .agrouter/config enabled --section
   cli.<name> --value false`).
4. When `doctor` reports an old generated wrapper (a line in
   `setup_incomplete` with `AP upgrade-wrapper`), run `AP upgrade-wrapper`.
   Setup, reconfigure and `set-docs` write an older generated wrapper again
   with its doc lists kept. They never overwrite a hand-written wrapper.
5. `.autopilot/config` keeps its template defaults. Response times
   (Stage 4b) go there when the user changes them for this repository.
   `[timeouts]`, `[decision]`, `[epic]` and `[limits]` are the four autopilot
   sections. `[limits]` holds the retry limits of the steps. Setup asks no
   question about it ("The Retry Limits" in
   `../../autopilot/references/driver.md`).
   Offer `[epic] max_active_stories` (the stories of an epic that are active
   at the same time, default 3) only when the output of `AP config-summary`
   holds `max_active_stories`. With no field, do not set the key: an older CLI
   ignores it.
6. Do not edit the root `.gitignore`. The runner writes
   `.ralphex/.gitignore` (`progress/`, `worktrees/`) and the router writes
   `.agrouter/.gitignore` (`logs/`). Each file ignores itself: do not commit
   it.
7. Show the result with `AP config-show` for each written file, then run
   `AP doctor --json`: `cli_config.executor` must match the choice,
   `cli_config.spec_problems` must be empty, `repo_configs` must show
   `full` for every file, `setup_incomplete` must not list a repository
   config, and `reviews.execution.usable` must be true
   (it checks login, `codex_command` and the sandbox); fix any listed key.
   Show "The Session Resume" again, from this report.

Finally recommend committing the files ("Committing"), and explain why: an
uncommitted config blocks runs on the default branch, and teammates need it.
Keeping them local is the alternative.

8. Run `AP layout`. When `missing` lists folders, offer `AP layout
   --create` (Recommended): it makes `docs/designs/`, the plans folder,
   `docs/backlog/` and the backlog README skeleton
   (`../../autopilot/references/docs-layout.md`). It changes no other file.
   Show each `problems` entry with its fix: a `plans_dir` that holds
   `docs/designs/` must move beside it.

## Choice 2: Fixed Models

Claude Code or Codex runs directly with fixed models, so neither agrouter nor
the key is needed. The user comes here from the model question (Stage 2).
`AP setup repo --models fixed` writes the whole recipe: no other command is
needed.

| Part | With choice 2 |
|---|---|
| Questions 3, 4 and 5 | skip: the answer is known, and no router reads docs |
| `.agrouter/config` | not written: no run reads it |
| The router wrapper and the router keys | not written |

An `.agrouter/config` and a wrapper that exist already stay as they are.

The command writes the fixed models of `AP setup models` for the executor.
They come from one data file of the CLI, so a change of a model name is a
change of that file. To use another model for one phase, ask for it as
`model:effort` and offer the models of the executor from `AP catalog`. When
it has none (no router config), offer the model names of the executor:

| Executor | Names |
|---|---|
| Claude | `opus`, `sonnet` or `haiku` |
| Codex | the names that `/model` in the Codex CLI shows |

Write the pick with `AP config-set .ralphex/config <key> --value <v>`. A
`design_model` that holds `:` (from an old routed config or a global one)
stops the fallback to `plan_model`: run `AP config-unset .ralphex/config
design_model`, then run `doctor`. When `phase_sources` still shows a global
`design_model`, ask whether this repository inherits it or writes the
`plan_model` value locally.

The command also writes `[decision] <host>_model` in `.autopilot/config`. A
decision start in a repository with no router reads it. The start of the report
model reads `[decision] claude_model` too.

Continue with write steps 5 to 8. Then run
the `doctor` command of Stage 1 again: `cli_config.uses_router` must be
false, and `setup_gate.required` must list no `agrouter` and no
`classifier_key` item.

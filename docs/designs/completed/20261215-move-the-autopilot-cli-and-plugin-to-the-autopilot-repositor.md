# Move the Autopilot CLI and plugin to the Autopilot repository and prepare CLI 1.0.0 and plugin 2.3.0

| | |
|---|---|
| Status | Not started. |
| Date | 2026-12-15 |
| Scope | This repository (`svtlv/autopilot`): the Python CLI, the plugin, the tests, CI, the release pipeline, the install scripts, the Homebrew cask, the agent context and the backlog. The source is `svtlv/cc-stuff` at commit 05cea83 (autopilot 2.2.1), read-only. |
| How it was made | The owner wrote the task and the owner decisions. `ralphex --design` read both repositories and the release setup of `svtlv/agrouter` and `svtlv/ralphex`. The owner decided the points of the task. The agent decided the rest and lists each choice in the Decision log. |
| Next step | Each story in [Implementation stories](#6-implementation-stories) becomes its own plan in `docs/plans/`. The plan of a story settles its open questions. This file is in `docs/designs/` because the runner treats every file in `docs/plans/` as a plan. |

<!-- autopilot:steps -->
| Story | Title | Depends on | State | Plan | Branch | PR |
|---|---|---|---|---|---|---|
| 1 | Import the code and the tests, and run CI on three systems | none | done | `docs/plans/20261215-import-the-code-and-the-tests-and-run-ci.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-1-import-the-code-and-the-tests-and-run-ci` | [#1](https://github.com/svtlv/autopilot/pull/1) |
| 2 | Agent context: AGENTS.md, CLAUDE.md and the doc settings | 1 | done | `docs/plans/20261216-agent-context-agents-md-claude-md-and-the-doc-settings.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-2-agent-context-agents-md-claude-md-and-th` | [#2](https://github.com/svtlv/autopilot/pull/2) |
| 3 | Move the open backlog items and add the Go rewrite item | 1 | done | `docs/plans/20261216-move-the-open-backlog-items-and-add-the-go-rewrite-item.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-3-move-the-open-backlog-items-and-add-the` | [#3](https://github.com/svtlv/autopilot/pull/3) |
| 4 | Remove the worker-path code | 2 | done | `docs/plans/20261216-remove-the-worker-path-code.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-4-remove-the-worker-path-code` | [#4](https://github.com/svtlv/autopilot/pull/4) |
| 5 | Isolate the older tests and use one lock stale name | 4 | done | `docs/plans/20261216-isolate-the-older-tests-and-use-one-lock-stale-name.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-5-isolate-the-older-tests-and-use-one-lock` | [#6](https://github.com/svtlv/autopilot/pull/6) |
| 6 | Restart a lost conductor in flow recover | 4 | done | `docs/plans/20261216-restart-a-lost-conductor-in-flow-recover.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-6-restart-a-lost-conductor-in-flow-recover` | [#5](https://github.com/svtlv/autopilot/pull/5) |
| 7 | Make the CLI run on its own | 5, 6 | done | `docs/plans/20261216-make-the-cli-run-on-its-own.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-7-make-the-cli-run-on-its-own` | [#7](https://github.com/svtlv/autopilot/pull/7) |
| 8 | The plugin calls the installed CLI | 7 | done | `docs/plans/20261216-the-plugin-calls-the-installed-cli.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-8-the-plugin-calls-the-installed-cli` | [#9](https://github.com/svtlv/autopilot/pull/9) |
| 9 | Terminal setup and two model choices (Agrouter or fixed models) | 8 | done | `docs/plans/20261216-terminal-setup-and-fixed-model-setup.md` | `bugfix/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-9-terminal-setup-and-fixed-model-setup` | [#13](https://github.com/svtlv/autopilot/pull/13) |
| 10 | The terminal flow | 7 | done | `docs/plans/20261216-the-terminal-flow.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-10-the-terminal-flow` | [#10](https://github.com/svtlv/autopilot/pull/10) |
| 11 | The release pipeline | 7 | done | `docs/plans/20261216-the-release-pipeline.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-11-the-release-pipeline` | [#8](https://github.com/svtlv/autopilot/pull/8) |
| 12 | Install scripts | 11 | done | `docs/plans/20261216-install-scripts.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-12-install-scripts` | [#11](https://github.com/svtlv/autopilot/pull/11) |
| 13 | Upgrade from the old plugin | 7 | done | `docs/plans/20261216-upgrade-from-the-old-plugin.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-13-upgrade-from-the-old-plugin` | [#12](https://github.com/svtlv/autopilot/pull/12) |
| 14 | Prepare CLI 1.0.0 and plugin 2.3.0 | 9, 10, 12, 13 | done | `docs/plans/20261216-prepare-cli-1-0-0-and-plugin-2-3-0.md` | `feature/move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor-14-prepare-cli-1-0-0-and-plugin-2-3-0` | [#14](https://github.com/svtlv/autopilot/pull/14) |
<!-- /autopilot:steps -->

## 1. Goal

Autopilot lives in `cc-stuff` today, next to other plugins. This epic moves the CLI, the plugin, the tests and the open backlog to this repository. The CLI and the plugin have separate versions and releases: CLI 1.0.0 with the tag `v1.0.0`, and plugin 2.3.0 with no tag. The CLI runs on its own from an installed command. The plugin calls that command and lets the user control the same flow from chat. A tag releases the CLI. A merged version bump releases the plugin, as in `cc-stuff` today. The user installs the CLI with Homebrew or an install script, and the plugin from either `cc-stuff` marketplace.

The epic also removes the dead worker-path code early, and it fixes four related backlog items that touch the same code.

### Non-goals

- No change in `cc-stuff`. A separate pull request there removes Autopilot: its marketplace entries, README, AGENTS.md, test runner, CI and the moved files.
- No Go rewrite. The epic adds one backlog item for it.
- No tag and no release by any story. The owner pushes `v1.0.0` after the merge.
- No new dependency. The CLI stays Python 3.9+ with the standard library only.
- No change of the state folder, the state mirror or their formats.
- No move of the Ralphex or Agrouter code. Ralphex stays a separate install.
- No fix of the backlog items that only move (60 items, the test runner item and the quota item). A real issue that a story finds becomes a new backlog item.
- No copy of the Git history. The history stays in `cc-stuff` at 05cea83.

## 2. Today

This repository has `README.md` (one line), `LICENSE`, the configs of the runner, the router and Autopilot (`.ralphex/config`, `.agrouter/config`, `.autopilot/config`), the Codex wrapper `.ralphex/scripts/codex-agrouter.sh`, and empty `docs/backlog/`, `docs/designs/` and `docs/plans/completed/`. It has no code, no CI and no AGENTS.md. `.ralphex/config` runs the plan runner through `agrouter exec claude --doc=README.md`. The wrapper passes only `README.md` as a doc.

In `cc-stuff` at 05cea83, Autopilot has these parts:

| Part | Where | Facts |
|---|---|---|
| Driver | `autopilot/skills/autopilot/scripts/autopilot_driver/` | About 40,000 lines of Python, standard library only, minimum Python 3.9. One entry file `autopilot.py` calls `cli.main`. |
| Plugin | `autopilot/` | Five skills, `hooks/hook.sh` and `hooks.json` (events `UserPromptSubmit` and `Stop`), and the manifests `.claude-plugin/plugin.json` and `.codex-plugin/plugin.json`, both 2.2.1. |
| Tests | `tests/` | About 98 `test_autopilot*.py` files, fences (`autopilot_fence.py`, `temp_home.py`, `autopilot_ready.py`, `autopilot_route.py`) and fixtures. |
| Scripts | `scripts/` | `run_tests.py` (unit, integration and all sets, retries, shards) and `validate_plugins.py` (checks the `cc-stuff` registries). |
| CI | `.github/workflows/tests.yml` | `run_tests.py --all` on Ubuntu, macOS and Windows. |
| Rules | `AGENTS.md` | The driver rules, the test isolation rules and the test commands. |
| Backlog | `docs/backlog/` | 66 files with `autopilot` in the name, 22 with `worth: later` and 44 with `worth: yes`. Their links point to `../designs/completed/` and `../plans/`. |

The driver depends on the plugin folder in these places:

- `common.SCRIPT` is the path of `autopilot.py`. Detached processes and the watchdog job (`watchdogjob.own_job`) start the driver through it.
- `watchdogjob.plugin_version` and `configchanges.MANIFEST` read the version from `plugin.json`. `configchanges.SKILL` reads `SKILL.md`.
- `decidejob.SKILL_TEXT` reads `autopilot-design/references/decision-model.md`. `templates.write_wrapper` copies `autopilot-setup/assets/`.
- `hook.sh` starts `skills/autopilot/scripts/autopilot.py`. Each skill runs `python3 <path>` (`AP` in the docs).
- Messages (`setupcli`, `flowtext`, `recover`) name skills and `references/*.md`. `tests/test_autopilot_layout.py` checks the skill documents together with the driver.

Release setup of the sister repositories: `svtlv/agrouter` and `svtlv/ralphex` run `.github/workflows/release.yml` on a pushed tag `v*`. It checks the tag format and that the commit is an ancestor of `origin/master`, runs the tests, and starts GoReleaser. GoReleaser builds archives for Linux, macOS and Windows, writes `checksums.txt`, publishes the release with generated notes and opens a pull request that updates `Casks/<name>.rb`. `scripts/install.sh` and `scripts/install-windows.ps1` download the archive, check its SHA-256 against `checksums.txt` and install without root. GoReleaser builds Go programs. The Autopilot CLI is a Python tree.

## 3. Target architecture

```
                          svtlv/autopilot
        ┌───────────────────────────────────────────────┐
        │ cli/      Python driver, entry command,       │
        │           data files (decision model, wrapper)│
        │ plugin/   skills + hooks → call `autopilot`   │
        │ tests/ scripts/ docs/ Casks/ .github/         │
        └───────────────┬───────────────────────────────┘
        ┌───────────────┴──────────────────┐
        │ tag v1.0.0 (owner pushes it)     │ merge of a version bump in `plugin/`
        ▼                                  ▼
 check tag + master, run tests,     cc-stuff marketplaces (git-subdir, path plugin,
 archives, checksums.txt,           default branch) and the marketplace of this
 GitHub release, cask PR            repository (its own folder `plugin/`)
        │                                  │
        ▼                                  │
 brew cask, install.sh,                    │
 install-windows.ps1                       │
        └───────┐                          └───────────┐
                ▼                                      ▼
        installed `autopilot` ◀── hooks and skills ── plugin in Claude Code / Codex
                │
                ▼
   state folder + state mirror (same places, same formats)
```
**Note:** a tag releases the CLI, and the user installs it by Homebrew or a script. Each marketplace reads the plugin from `master` of this repository. So a plugin release is one version bump here, with no change in `cc-stuff`. The plugin calls the installed command. The CLI owns the state.

### Versions and compatibility

- The CLI starts at 1.0.0 and the plugin at 2.3.0. The plugin continues the version line of the 2.2.1 plugin, so the hosts see an upgrade.
- The plugin names the CLI versions that it accepts in one file of `plugin/`: `>=1.0.0,<2.0.0` for plugin 2.3.0. The minimum rises only when the plugin needs a newer command.
- In one major version, the CLI does not remove or change a command, an option or an output field that a released plugin uses. CI runs the CLI calls of the plugin against the CLI of the checkout. `master` holds the released plugin, so a change of the CLI cannot break it unseen.
- The plugin version is only in this repository (both manifests and the skill metadata, checked by a test). A marketplace entry has no `version`, no `sha` and no `ref`: it follows `master`. A `version` or a `sha` there would need a change in `cc-stuff` for each plugin release.
- A merge into `master` releases the plugin. So each pull request into `master` that changes `plugin/` bumps the plugin version (in this epic, story 14 does it once; Claude Code reads only a new version; Codex can also take a changed text with the same version). A plugin change that needs a new CLI command merges only after that CLI release, and it raises the minimum CLI version.
- The 2.2.1 plugin has one version for both parts, and CLI 1.0.0 is a lower number. `watchdogjob.outdated` replaces a job only when its version is lower than the own version. So a plain comparison keeps the old watchdog, and a 2.2.1 plugin that still runs replaces the new one. Story 13 solves both directions. No other code may compare a CLI version with a version of the old plugin line.

Layout of this repository: `cli/` holds the entry file, the `autopilot_driver/` package and its data files. `plugin/` holds only what the hosts load: manifests, skills, references and hooks. A marketplace Git source with a path takes only `plugin/`, so the plugin has no file outside it.

The CLI archive has one launcher (`autopilot`, and `autopilot.cmd` for Windows) and a `lib/` folder with the driver and its data. The launcher finds a working Python 3.9+ and runs the entry file by its own real path. Python code has no native part, so there is one archive for each OS, not for each CPU. A build script (`scripts/build_release.py`) writes the archives, `checksums.txt` and the cask file. The release workflow replaces GoReleaser with this script and the `gh` command. It keeps the same checks, the same outputs and the same cask pull request.

## 4. Components

| Component | Change | Owns |
|---|---|---|
| `cli/` driver | New here (moved). Loses the worker-path code. Reads its version, decision model, wrappers and templates from its own files. Gets `autopilot setup`, `flow start --watch`, `flow watch` and the `[decision]` config section. Restarts a lost conductor in `flow recover`. Uses one lock stale hook. | Flow logic, the state folder and the mirror, the config files and the hook logic |
| `plugin/` | New here (moved). Skills and hooks call `autopilot`. Names the accepted CLI versions and checks the installed one. Registers or drops the `session-start` hook. Manifests at 2.3.0. | Chat prompts and the chat side of each flow |
| `tests/`, `scripts/run_tests.py` | Moved. Isolated from user configs. Add tests for the standalone CLI, the terminal flow, the upgrade and the install scripts. | The test sets and their fences |
| `scripts/validate_plugins.py` | Rewritten for this repository: the plugin, both manifests, the one-plugin marketplace. | The plugin check |
| `scripts/build_release.py` | New. Builds archives, `checksums.txt` and the cask. | The archive layout |
| `.github/workflows/tests.yml` | New. Tests on Ubuntu, macOS and Windows. | CI |
| `.github/workflows/release.yml` | New. Starts on tag `v*`. | The CLI release |
| `Casks/autopilot.rb` | New. Updated by the release pull request. | The Homebrew cask |
| `scripts/install.sh`, `scripts/install-windows.ps1` | New. | The user install of the CLI |
| `.claude-plugin/marketplace.json`, `.agents/plugins/marketplace.json` | New (story 1 adds them, because the imported tests read them; story 8 finishes them). One plugin, for a direct install. | The direct marketplace |
| `AGENTS.md`, `CLAUDE.md`, `.ralphex/config`, the Codex wrapper | New or changed. Story 1 seeds `AGENTS.md`, because the imported tests read it. Story 2 completes it. | The agent context |
| `docs/backlog/` | 62 moved items, one Go rewrite item, a README index. | The backlog |
| `README.md`, `docs/releases/v1.0.0.md` | Install guide for both paths. Release notes with recovery steps. | The public docs |

## 5. Security

The install scripts download code and run it. Each script reads the tag from the release API or from a variable. It accepts only the tag format of the release workflow. It checks the SHA-256 of the archive against `checksums.txt` from the same release, and it needs no root. This is the same trust level as the agrouter scripts.

The release workflow gives read access (`contents: read`) to the whole workflow. The jobs that check the tag, run the tests and build the archives have read access only, and so does each dry run on a pull request. Only the publish job has `contents: write` and `pull-requests: write`. It starts only on a pushed tag `v*`, and only after the jobs that verify the tag format and that the tag commit is on `master` pass. The cask changes only through a pull request that the owner reviews. A release needs the repository setting that lets Actions open pull requests, as in agrouter.

The marketplace entries follow `master`. So a person who can push to `master` can change the plugin of each user. This is the same trust as in `cc-stuff` today. The rule of this repository that changes need a pull request protects it.

The driver keeps its secret rules: `ini.SECRET_KEY`, no secret in output, and repository text stays untrusted. `AUTOPILOT_CLI` stays the override of the plan runner and gets no second meaning. A hook that finds no `autopilot` command does nothing (it fails open).

A hook runs in the project folder, so a `PATH` lookup can select a program of the checkout: a relative or empty `PATH` entry, the current folder on Windows, a `PATH` folder inside the repository, or a file that links into it. A hook, and the version check of each skill, must find the command with the same exclusions as `toolcheck.lookup` and `held_back`, and must run only the absolute path that the lookup returns. If only a checkout file matches, the hook does nothing and prints no path. A test runs one table of cases through the lookup of the plugin and through `toolcheck.lookup`, and the two must agree.

Tests touch no real state. Each test uses its own folder from `mktemp -d`. No test deletes or writes the real autopilot state folder, a flow file or another worktree. The fences keep the mirror, the watchdog, the wake and the network check off. No story runs `setup-check --routing`, `notifications --test` or `probe account-resume` with real configs.

## 6. Implementation stories

Rules for every story plan:

- A test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.
- Side findings: fix a small issue inside the scope of the plan now. Record any other real issue as a backlog item in `docs/backlog/` (one file per item) and do not fix it in the plan.
- No story pushes a tag or publishes a release. A story that changes the CLI, the plugin or the release also updates the part of `AGENTS.md` that names it.

The brief of a story (`design.step_brief`) gives the scope of that story and not these shared rules. So each story below repeats the first two rules in its own list. Keep that line in the plan of the story.

Each story ships alone and keeps the repository working. Story 14 turns on the final result: CLI 1.0.0, plugin 2.3.0 and the install guide.

```
1 import ─┬─▶ 2 agent context ─▶ 4 worker path ─┬─▶ 5 test isolation ─┐
          │                                      └─▶ 6 lost conductor ─┴─▶ 7 standalone CLI ─┬─▶ 8 plugin ─▶ 9 setup ───────┐
          └─▶ 3 backlog                                                                     ├─▶ 10 terminal flow ──────────┤
                                                                                            ├─▶ 11 release ─▶ 12 install ──┼─▶ 14 releases
                                                                                            └─▶ 13 upgrade ────────────────┘
```
**Note:** story 1 comes first. Stories 2 and 3 follow in parallel. Story 4 follows story 2, because both change `AGENTS.md`. Stories 5 and 6 follow story 4. Story 7 needs 5 and 6, and so it also comes after story 4. After story 7, stories 8, 10, 11 and 13 can run in parallel (the runner starts at most 3 at a time). Story 9 follows story 8, because both change the setup skill. Story 12 follows 11. Story 14 needs 9, 10, 12 and 13.

### Story 1 — Import the code and the tests, and run CI on three systems
**Depends on:** none

- Copy `autopilot/` of `cc-stuff` at 05cea83 as a snapshot. The driver goes to `cli/` and the plugin to `plugin/`. Copy the autopilot tests, fences and fixtures to `tests/`, and `scripts/run_tests.py` and `scripts/validate_plugins.py` to `scripts/`.
- Change only paths and imports. Keep the version 2.2.1 and the test sets (unit, integration, all). Name the source commit in the commit message.
- Keep the split of `cli/` and `plugin/` working until stories 7 and 8 ship the standalone CLI and the plugin that calls it. For now `hook.sh` and the skill commands (`AP`) start the driver at its place in `cli/` by a path from the plugin folder. The driver reads the manifest, `SKILL.md`, the decision model and the wrapper assets from `plugin/` through one constants module. A test runs the hook, one skill command and each driver resource read (`common.SCRIPT`, `watchdogjob.plugin_version`, `configchanges.MANIFEST` and `SKILL`, `decidejob.SKILL_TEXT`, `templates.write_wrapper`) from the layout of this repository. This bridge works only inside a checkout, so no release comes from it. Story 7 removes it for the driver and story 8 for the plugin.
- Cover the files outside `cli/`, `plugin/` and `tests/` that the imported tests read: `AGENTS.md`, the items of `docs/backlog/`, both marketplace files and sections of `README.md`. Run the suite and list each such read. Add the cheap prerequisites in this story: a first `AGENTS.md` with the moved rules and corrected paths (story 2 completes it), both one-plugin marketplace files (story 8 finishes them) and the `README.md` sections that a test checks. Re-aim a test that needs a backlog item to `docs/backlog/` of this repository and make it check the items that exist, so it passes before and after story 3.
- Rewrite `validate_plugins.py` for this repository: the plugin folder, both manifests, and the manifest fields that point to this repository.
- Add `.python-version` and `.github/workflows/tests.yml` (Ubuntu, macOS, Windows, `run_tests.py --all --retries 2`).
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** the pull request passes `scripts/run_tests.py --all` and `validate_plugins.py` in CI on Ubuntu, macOS and Windows, the bridge test passes, no imported test reads a file that this repository lacks, and no moved file names a `cc-stuff` path.

### Story 2 — Agent context: AGENTS.md, CLAUDE.md and the doc settings
**Depends on:** 1

- Complete the `AGENTS.md` that story 1 seeded, from the autopilot rules of `cc-stuff` with corrected paths: the layout of this repository, the Python 3.9 minimum, the driver rules, the test isolation rules, the test commands and the skill conventions.
- Add the plan rules of this epic: the `mktemp -d` test rule and the side-finding rule.
- Add `CLAUDE.md` that includes `AGENTS.md`.
- Pass `AGENTS.md` as a `--doc` in `claude_args` of `.ralphex/config`, and add it to the docs of the Codex wrapper (regenerate the wrapper with the setup command, not by hand).
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** `CLAUDE.md` includes `AGENTS.md`, both `.ralphex/config` and the wrapper pass `AGENTS.md`, and a check shows that every path named in `AGENTS.md` exists.

### Story 3 — Move the open backlog items and add the Go rewrite item
**Depends on:** 1

- Copy the open autopilot items of `cc-stuff/docs/backlog/` to `docs/backlog/`: the 66 files with `autopilot` in the name, less the extract item (this epic) and the five items that stories 4, 5 and 6 and 8 fix, plus `20261209-run-tests-files-that-read-a-changed-file.md`. That makes 61 files.
- Add `20261206-agrouter-prompt-free-quota-command.md`. Its name has no `autopilot`, but it holds Autopilot work: the new `quota.py` step between the limit episode and the disk record, and the update of `limits.md`. That makes 62 files. Keep the `quota.py` follow-up as an open item here, with the paths of its acceptance criteria corrected. Link it to the Agrouter dependency: the `agrouter quota` command (an item of `svtlv/agrouter`, which does not exist yet) and the Agrouter item `claude-usage-probe-not-reported-on-some-plans.md`, as GitHub URLs of `svtlv/agrouter`. Search the other items of `cc-stuff/docs/backlog/` for `autopilot/` paths and for Autopilot work in their text (the items `20261201-partner-background-mode.md`, `20261206-agrouter-installer-get-filehash.md` and `20261206-agrouter-refuse-repository-classifier-key.md` also name Autopilot). Move each that holds real Autopilot work, and update the count.
- Correct each `where:` path to the new layout. Correct each link: items that move point to each other; a link to a completed design or plan, or to an item that stays in `cc-stuff`, becomes a GitHub URL pinned to 05cea83.
- Add the item to rewrite the project in Go. It names the archive and install script changes that the rewrite causes. Do not start it.
- Rebuild the index `docs/backlog/README.md` in the priority order of the source.
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** each moved item opens, every relative link in `docs/backlog/` resolves, the quota item links to the Agrouter dependency, and the Go rewrite item exists with `worth` and `priority` set.

### Story 4 — Remove the worker-path code
**Depends on:** 2

- Do the item `20261211-autopilot-remove-the-worker-path-code`: remove the chat worker claims, `handoff.py`, the worker briefs and items of `recover`, the `WORKER NEEDED` line, the value `off` of `timing.driver_steps` and its idle reasons.
- Keep `AP route-agent` and its test, because the side-work item needs it. Keep the conductor claim `driver` and the recovery items that `recoverchat.py` gives to the chat.
- Remove the tests of the old path and each use of `autopilot_ready.driver_off`. Update the docs and the `AGENTS.md` that story 2 completed so they no longer name `off`.
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** no module, document or test names the value `off` of `driver_steps`, `route-agent` still works, and the full test run passes.

### Story 5 — Isolate the older tests and use one lock stale name
**Depends on:** 4

- Do `20261207-autopilot-older-tests-read-user-configs`: each autopilot test module sets its own `HOME`, `USERPROFILE`, `AGROUTER_CONFIG_DIR`, `RALPHEX_CONFIG_DIR`, `AUTOPILOT_CONFIG` and `CODEX_HOME`, through `tests/autopilot_fence.py`.
- Do `20261206-autopilot-lock-stale-hook-names`: the driver reads one variable for the lock stale time. `driver.md` names it. A caller that gives a stale time keeps it.
- Add a traced run of the full suite (a test or a script) that fails when a test opens a config below the real home folder. The trace covers both the unit set and the integration set.
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** the traced run of the unit set and of the integration set (`run_tests.py --all`) opens no config of the real home, one lock variable remains, and the lock and kill tests pass.

### Story 6 — Restart a lost conductor in flow recover
**Depends on:** 4

- Do `20261210-autopilot-recover-lost-conductor`: `flow recover` for a flow with a running or waiting `conductor.json` and a dead pid gives one action that restarts the conductor (`AP flow conduct`, by the user). It gives no chat worker.
- Keep the present recovery for a flow with a done or stopped record and for a quiet flow.
- Test the case with a fake record and no real process.
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** the new test passes, the done and quiet cases keep their output, and the kill and recover tests pass.

### Story 7 — Make the CLI run on its own
**Depends on:** 5, 6

- Move the files that the driver reads from the plugin into `cli/` data: the decision model, the wrapper assets and the config templates. The plugin skills read them through the CLI. This removes the bridge of story 1 for the driver.
- The CLI reads its version from one file of its own. A test checks that a tag `v*` agrees with the CLI version. A second test checks that both manifests and the skill metadata agree. No test compares the CLI version with the plugin version.
- Add the `autopilot` command for users and hooks (`autopilot` launcher and `autopilot.cmd`). It finds Python and runs the entry file by its real path, also through a link.
- Keep the Python entry point distinct from the launchers. `common.SCRIPT` stays the path of the Python entry file (`cli/autopilot.py`). `jobs`, `conductlaunch` and `watchdogjob` keep passing it to the Python interpreter (`sys.executable`), and they never start the shell or `.cmd` launcher as a Python script. Add a second constant for the launcher, and use it only in text for the user and in hooks. A test checks that no code path hands a launcher to Python and no code path hands the entry file to the shell.
- Change messages so that they name commands or text that the CLI prints, not plugin files. Re-aim the layout tests.
- Keep `AUTOPILOT_CLI` as the runner override.
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** a test copies only `cli/` to a new folder (no `plugin/`, no sibling files) and runs `autopilot --version`, `doctor` and a fake-runner flow from there. In the same test, a decision job gets the packaged decision-model text (the prompt that the fake runner receives holds the text of the data file), and `write_wrapper` writes the wrapper from the packaged assets (the written file equals the data file). The detached conductor and the watchdog job start from the copy. The full test run passes.

### Story 8 — The plugin calls the installed CLI
**Depends on:** 7

- Skills and `hook.sh` call the installed `autopilot` command. Remove the driver path and the bridge of story 1 from the skills and the hook. The hook fails open when no command exists.
- Find the command with the exclusions of `toolcheck.lookup` (see Security): the hook and the version check of each skill run only the absolute path that this lookup returns, and a checkout file never runs.
- The plugin has one file with the CLI versions that it accepts ("Versions and compatibility"). It checks the installed CLI against that range and, when the CLI is outside it, prints the install or upgrade command. Test a CLI below, inside and above the range.
- Add the contract test: it lists each CLI command, option and output field that the skills and hooks use, and runs them against the CLI.
- Do `20261207-autopilot-session-start-hook`: register `session-start` for both hosts with a test, or remove the event and its docs.
- Set the manifests to this repository (`homepage`, `repository`). Finish the one-plugin marketplaces that story 1 added, for Claude Code and Codex. Give them a name that differs from the `cc-stuff` marketplace. Their entries use the folder `./plugin` of this repository (a relative path for Claude Code, a `local` source for Codex), so `codex plugin marketplace upgrade` also updates the installed plugin. Update `validate_plugins.py`.
- Change only one part of the setup skill: the step that guides the CLI install or upgrade. Story 9 changes the rest of that skill.
- Test the marketplace sources with isolated Git fixtures. In a `mktemp -d` folder, make a Git repository that holds `plugin/` and its own marketplace files, and a second repository with a marketplace file with a `git-subdir` source, `path: plugin` and no `ref`, one for each host. Set the host config folders (`HOME`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`) to new folders in the same place. Install the plugin from each marketplace with the host commands. Check that the installed copy holds only the files of `plugin/`, and that its skills and hooks call a fake `autopilot` on `PATH` and no driver path. Then bump the plugin version in the first repository only, and check that each host gets it from both marketplaces. A manual check on 2026-12-15 showed: Claude Code gets it with `claude plugin marketplace update` and `claude plugin update`. Codex gets it from the marketplace of this repository with `codex plugin marketplace upgrade`. From `cc-stuff`, Codex needs `codex plugin add` again, because `upgrade` sees no change in the marketplace repository.
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** the fake-`autopilot` test shows that each skill and each hook calls it and not a driver path, a checkout file on `PATH` never runs, a missing CLI gives the install message, the Git marketplace fixture installs and updates in both hosts with no commit in the marketplace repository (see question 16 for a host that cannot run in CI) and `validate_plugins.py` passes.

### Story 9 — Terminal setup and two model choices (Agrouter or fixed models)
**Depends on:** 8

- First add `autopilot setup` and its subcommands, and test them. It checks the dependencies (Ralphex version, Git, `gh`, agent CLIs) and guides the user through `~/.config/autopilot/config`, `.autopilot/config` and `.ralphex/config`. The plan fixes the names and the output of these commands in one list, and the skill uses only that list.
- Then switch the setup skill to those commands. Story 8 changed only its install and upgrade step, so this story changes the rest of the skill. The skill must not call a command before the commands pass their tests.
- A new setup asks for the executor (Claude or Codex) and then for one model choice. Choice 1, recommended: Agrouter chooses the model for each step (it needs agrouter and a classifier key). Choice 2: fixed models, with no Agrouter and no key. Choice 1 writes the routed configs with the existing recipes. Choice 2 writes the models of the executor in `design_model`, `plan_model`, `task_model` and `review_model` of `.ralphex/config`, and models that the Codex CLI accepts for the Codex executor, because Ralphex passes the phase models to Codex too. It also writes a model for the same executor in the `[decision]` section of `.autopilot/config`. The names for each executor live in one data table of the CLI. The commands install nothing and never ask for, read aloud or print a key. A new repository must name the choice (`--models agrouter|fixed`): there is no silent default.
- The decision model start reads `[decision]` when no router is on. A repository that already uses Agrouter keeps its routed setup and ignores `[decision]`. A change of the choice needs `--replace`.
- Check that the selected Ralphex supports the needed commands. Print the install or upgrade command when it does not.
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** a test makes a setup for each executor (Claude and Codex) and each choice. For fixed models it uses a new repository with no Agrouter and no classifier key, checks that each model name belongs to its executor, and a flow start passes the setup gate. For Agrouter it checks the routed files with a fake agrouter. A routed fixture repository still passes its checks.

### Story 10 — The terminal flow
**Depends on:** 7

- Add `autopilot flow start --watch` and `autopilot flow watch --flow <id>`. The watcher uses the same question queue and conductor as the skill.
- A terminal flow that starts from a plan skips triage. `flow start --plan <file>` alone still enters triage, so `--watch` with `--plan` passes `--kind simple`, and the flow starts at the plan step. Without `--plan`, the watcher asks the triage question.
- The watcher asks triage and review questions, shows progress and prints the final report with the pull request.
- The deadline of a question starts at the event `question shown`, as in the queue. The watcher records that event when it prints the question, and it shows the deadline and the answer taken on expiry. It keeps watching while it waits for terminal input, so a question that expires clears the prompt, prints the answer taken and goes on with no reply from the user.
- Each `flow next` call takes the watcher lease that chat shares. When chat takes the lease, the terminal watcher stops polling `flow next`, answers nothing, prints that chat took over and how to take it back (`flow watch`). When the terminal takes the lease from chat, chat stops in the same way. The plan defines the rule for a lease that another live watcher holds.
- `Ctrl+C` closes the watcher only. The flow continues, and the user can reattach from the terminal or from chat.
- Keep `flow next --json` and `question answer` unchanged.
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** a test with a fake runner starts a flow with `--watch`, answers a question in the terminal, ends the watcher with an interrupt, reattaches with `flow watch` and reads the final report. More tests show that: a flow started with `--watch --plan` shows no triage question; a question that expires (fake clock, started at `question shown`) clears with no input and shows the answer taken; and, with a question open, a chat takeover stops the terminal polling (a call count shows it) and a terminal takeover stops chat, in both directions, with the answer recorded once.

### Story 11 — The release pipeline
**Depends on:** 7

- Add `scripts/build_release.py`: it builds the archives of each OS (`tar.gz` for Linux and macOS, `zip` for Windows) with the launcher, `lib/`, `LICENSE` and `README.md`, then `checksums.txt` and `Casks/autopilot.rb`.
- Add `.github/workflows/release.yml` on tag `v*`: check the tag format and that its commit is on `master`, run the tests, build, publish the release with generated notes and the notes file, and open the cask pull request. The cask gives the Python dependency.
- Give the workflow read access (`contents: read`). The check, test and build jobs keep it. Only the publish job has `contents: write` and `pull-requests: write`, and it needs the check, test and build jobs and runs only for a pushed tag. A test reads the workflow files as text and checks that no write permission appears at workflow level or in a job that a pull request can start.
- Add a dry-run job (manual or on pull request) with read access only. It builds the archives without publishing. A smoke test unpacks each archive in a new folder and runs `autopilot --version`.
- Test the generated cask with a real Homebrew install. A CI job on macOS builds the dry-run archive, makes a local tap in a new folder with the generated cask (it points to the local archive and its checksum), runs `brew install --cask`, then runs the linked `autopilot` from the Homebrew `bin` folder. The run must show that the launcher finds Python 3.9+ and `lib/` through the link (`autopilot --version` and `autopilot doctor`). The job then uninstalls the cask. It runs only in CI and skips on a developer machine, so it never writes the real Homebrew folders there.
- Add `Casks/` and the release rules to `AGENTS.md`.
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** the dry run builds all archives and passes the smoke test in CI on the three systems, the Homebrew install test passes on macOS, and the permission test passes. No tag is pushed.

### Story 12 — Install scripts
**Depends on:** 11

- Add `scripts/install.sh` (Linux and macOS) and `scripts/install-windows.ps1`, in the style of the agrouter scripts: latest or pinned CLI version, the tag check, the SHA-256 check against `checksums.txt`, no root, a user install folder, a `PATH` hint.
- Check for Python 3.9+. Print how to install it when missing.
- Add tests like `ralphex/scripts/install_test.py`: a local fake release folder, a checksum mismatch and a bad tag.
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** the tests pass on the three systems, and the scripts install a dry-run archive from a local folder and print a working `autopilot --version`.

### Story 13 — Upgrade from the old plugin
**Depends on:** 7

- Add a fixture: a state folder made by the 2.2.1 driver (one finished flow and one active flow). A test resumes the active flow with the new CLI and checks that the formats and places did not change.
- Move the old watchdog job to the Python entry file of the installed CLI. The first new call replaces a job of the 2.2.1 plugin, although CLI 1.0.0 is a lower number. While a chat still runs the 2.2.1 plugin, its driver does not replace the new job (it compares the `version` field of `job.json`), so the two never replace each other in a loop. One watchdog serves the state folder during the upgrade. Test both directions with the real 2.2.1 check and a fake job manager, and a later upgrade from CLI 1.0.0 to 1.0.1.
- Add a pending decision job to the fixture. A 2.2.1 decision job stores absolute paths of the old plugin in `job.md` (the driver, the decision model). Test recovery with the old plugin folder absent: `flow recover` finds the job whose paths no longer exist, writes a new `job.md` that uses the installed command and the packaged decision model, and starts the job again. If the job cannot start, the question takes its recommended answer after its deadline. The formats and places of the state do not change.
- Write the recovery steps for a legacy flow that needs them, and for a pending decision. Story 14 puts them in the release notes.
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** the resume test, the one-watchdog test and the pending-decision recovery test (old plugin absent) pass with the fixture, and the recovery steps for legacy flows and pending decisions exist in the story plan result.

### Story 14 — Prepare CLI 1.0.0 and plugin 2.3.0
**Depends on:** 9, 10, 12, 13

- Set the version 1.0.0 in the CLI, and 2.3.0 in both manifests and the skill metadata. The accepted CLI range of the plugin is `>=1.0.0,<2.0.0`. The agreement tests must pass.
- Write the `README.md`: install the CLI (Homebrew, scripts), install the plugin (both `cc-stuff` marketplaces and the direct marketplace), the terminal path and the chat path, and the Ralphex dependency. Explain the two versions, the update commands of each part (also `codex plugin add` again for Codex with the `cc-stuff` marketplace), and that a user adds only one of the two marketplaces.
- Write `docs/releases/v1.0.0.md` with the recovery steps and the exact marketplace entries for the `cc-stuff` pull request: a Claude entry and a Codex entry with `git-subdir` and `path: plugin`, with no `ref`, no `version` and no `sha`.
- Write the release steps for the owner in `AGENTS.md`: let Actions open pull requests, push `v1.0.0`, merge the cask pull request, then merge the `cc-stuff` pull request. For a later plugin release: bump the version and merge.
- Add an end-to-end test: the archive installed with no plugin, a fixed-model setup, a terminal flow with a fake runner.
- Plan rules: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` and do not fix it.
- **Done when:** version checks pass for CLI 1.0.0 and plugin 2.3.0, the end-to-end test passes in CI on the three systems, and the dry run of the release builds archives that carry 1.0.0.

## 7. Open questions, settled per story

The plan of each story settles the questions of its rows and records the answer. The defaults are proposals, not decisions.

| # | Story | Question | Proposed default |
|---|---|---|---|
| 1 | 1 | Which reference documents stay in `plugin/` and which move to `docs/`? | Keep all in `plugin/`, including `driver.md`, because installed skills refer to it and a marketplace install takes only `plugin/`. If a plan moves `driver.md` to `docs/architecture/`, it must also give each skill a working way to read it (a command of the CLI that prints it) and test that. |
| 2 | 2 | Which `cc-stuff` rules does `AGENTS.md` drop? | Drop the rules of other plugins and the marketplace registry rules. |
| 3 | 3 | Where do links to completed plans and designs point? | To GitHub URLs pinned to 05cea83. |
| 4 | 7 | Which messages stay when no plugin exists? | Messages name CLI commands. A message that needs long text prints it from the CLI data. |
| 5 | 7 | Does the launcher need its own override variable? | No. Use the real path of the launcher. |
| 6 | 8 | How does `hook.sh` find `autopilot.cmd` on Windows? | Search `PATH`, then the install folders of the scripts, with the same checkout exclusions as `toolcheck.lookup` (a current-folder match never runs). |
| 7 | 8 | Register or remove the `session-start` hook? | Register it for both hosts if the host test passes; otherwise remove it. |
| 8 | 8 | Where does the plugin keep the range of accepted CLI versions? | In one small data file of `plugin/` that the hook and the skills read. The rule itself is decided ("Versions and compatibility"). |
| 9 | 9 | Which fixed models does a new setup write? | For the Claude executor: `opus:high`, `opus:medium` and `sonnet:medium` as in the backlog item, with a `[decision]` line. For the Codex executor: models that the Codex CLI accepts, chosen from the phase model rules of Ralphex. One table in the CLI holds both sets. Answer (story 9): the fixed models are the choice for a user who wants no Agrouter. One data file of the CLI holds them (`cli/autopilot_driver/data/fixed-models.json`). Claude executor: `plan_model` and `design_model` = `opus:high`, `task_model` = `opus:medium`, `review_model` = `sonnet:medium`, `[decision] claude_model = sonnet:medium`, and `codex_model = gpt-6.2-sol` with `codex_reasoning_effort = high` for the external review. Codex executor: `gpt-6.2-sol` with `high` for plan and design and `medium` for task and review. The table uses no phase effort `max`, because Ralphex drops it for Codex. |
| 10 | 10 | How does the watcher poll? | Poll `flow next --json` each few seconds with the same lease as the skill. Stop polling when the lease goes to chat. Keep polling while the terminal waits for input. |
| 11 | 11 | Which Python does the cask require? | A formula dependency on the current `python@3` formula. |
| 12 | 11 | Is a GoReleaser builder usable for a Python tree? | No. The plan confirms it and keeps `build_release.py`. |
| 13 | 12 | Where do the scripts install the files? | Launcher in `~/.local/bin`, `lib/` in `~/.local/share/autopilot/<version>`. On Windows: `%LOCALAPPDATA%\Programs\autopilot`. |
| 14 | 13 | How is the 2.2.1 fixture made? | Run the 05cea83 driver once in a new folder and commit the result as a fixture. |
| 15 | 14 | How do the release notes join the generated notes? | Pass the notes file of the tag (`docs/releases/<tag>.md`) with `--notes-file` and add `--generate-notes`. Answer (story 14): keep the default. `release.yml` (story 11) already passes `docs/releases/<tag>.md` with `--notes-file` and adds `--generate-notes`, so story 14 adds `docs/releases/v1.0.0.md` and a test of it (`tests/test_release_notes.py`) and does not change the workflow. |
| 16 | 8 | Which host commands install a plugin from a Git marketplace without a login in CI? | Use the host commands for a marketplace add and a plugin install. If a host needs a login in CI, keep the Git fixture check for that host, run the host install by hand once, and record the result in the release notes. |

## 8. Decision log

| Decision | Alternatives considered | Why | Decided by |
|---|---|---|---|
| Separate versions: CLI 1.0.0 (`v1.0.0`) and plugin 2.3.0 (no tag) | One version and one tag for both parts | A change of the CLI does not always change the plugin, so each part has its own release. | Owner |
| A plugin release is a merged version bump in this repository. The marketplaces follow `master` | A plugin tag with a release branch; a pinned tag in `cc-stuff` | The owner wants one place to change and no additional step. It works as in `cc-stuff` today. | Owner |
| Release as in agrouter and ralphex: tag, checks, tests, archives, `checksums.txt`, notes, cask pull request, install scripts | `pipx`, PyPI | The owner picked the same method. `pipx` needs package metadata and a Python on the user machine for each update. | Owner |
| The CLI stays Python, standard library only, in 1.0.0 | Rewrite in Go first | A rewrite would delay the move. A backlog item records it. | Owner |
| No tag and no release in any story | A story that tags | The owner pushes the tag after the merge. | Owner |
| Do five related items in the epic | Move them as backlog items | They touch the same code. The worker-path removal goes first, so less code stays. | Owner |
| Move every other open autopilot item | Leave them in `cc-stuff` | The code moves, so its backlog moves. | Owner |
| Keep `AP route-agent` | Remove it with the worker path | The side-work item needs it. | Agent |
| A Python build script and `gh` replace GoReleaser | GoReleaser with a stub Go build; a Go launcher | GoReleaser builds Go programs. A stub would add Go code that the later rewrite replaces. The script keeps the same checks and outputs. | Agent |
| One archive for each OS, not each CPU | Archives for each OS and CPU | The code has no native part. The Go item notes the change back. | Agent |
| Layout `cli/`, `plugin/`, `tests/`, `scripts/` | The plugin at the repository root | A Git source with a path takes only `plugin/`, so the plugin cannot rely on `cli/` files. | Agent |
| `cc-stuff` entries use `git-subdir` and `path: plugin` with no `ref` | A source of the repository root | Both hosts support `git-subdir` with `ref`, and the plugin stays small. | Agent |
| Add a one-plugin marketplace to this repository | Marketplaces in `cc-stuff` only | It costs little and the backlog item allows it. | Agent |
| Import a snapshot, not the history | `git filter-repo` or a subtree merge | The history stays in `cc-stuff` at 05cea83. A snapshot keeps this repository clean. | Agent |
| Agrouter is the recommended choice of a new setup. The fixed models are the alternative, with no Agrouter and no key. A new repository must name the choice | Fixed models as the default, with Agrouter opt-in | The owner decided it. Agrouter routes each step to a fitting model. The fixed models suit a user who wants no router and no key. | Owner |
| Story order: import, worker-path removal and the fixes first, then the standalone CLI, then the features | Do the features before the removal | Less code moves and changes. Stories that edit the same files run in sequence. | Agent |
| Story 1 keeps a bridge between `cli/` and `plugin/` and seeds the files that the imported tests read | Adapt every test to skip missing files | The repository must work after each story. Story 7 removes the bridge for the driver and story 8 for the plugin. | Agent |
| Python entry file and shell launcher stay separate | One launcher for all starts | Detached jobs pass the entry file to Python. A shell or `.cmd` launcher is not a Python file. | Agent |
| Story 4 follows story 2, and story 9 follows story 8 | Run them in parallel | Each pair edits one file (`AGENTS.md`, the setup skill). Sequence avoids conflicts. | Agent |
| The workflow reads by default and only the publish job writes | Write access for the whole workflow | A pull request dry run must never hold a write token. | Agent |
| Hooks find the CLI with the exclusions of `toolcheck.lookup` | A plain `PATH` lookup | A hook runs in the project folder, and a checkout file must not run. | Agent |

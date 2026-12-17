# Story 3: The side-work record and its work place

## Overview
Add `AP side start`, `show`, `done`, `list` and `clean`. The driver keeps one record `flows/<flow>/side.json` for each flow. It holds the side tasks with fixed fields only (no free text). A task has a work place of kind `none` (the default), `worktree` or `dir`. The subagent writes `flows/<flow>/side/<id>/result.txt`. The driver sees the file and moves the task from `running` to `ended`. Only the chat calls `done`. `side clean` and `cleanup.clean_flow` remove the worktree and branch of a `done` task with the checks of `cleanup.folder_blockers`. `flow stop` marks open tasks `stopped`.

Routing (agrouter, type `side`), `flow next`, `flow status`, `report` and `flow recover` belong to story 4. This story stores `route` as `{"host": H}` only. Story 4 fills the model and the effort.

### Open questions settled here (record in driver.md)
- Question 2 (branch safe to delete): `side clean` deletes the local branch only when (a) no commit of it is held by no other branch (local or remote-tracking): `git rev-list <branch> --not --exclude=refs/heads/<branch> --branches --remotes` is empty, (b) the folder passes `folder_blockers`, and (c) the tip did not move between the check and the delete. Then it runs `git update-ref -d refs/heads/<branch> <sha>` with the sha that the check read, so Git itself fails the delete when the tip moved (the own check replaces `git branch -d`, because `-d` compares only with HEAD of the repository and a task can start on `epic/<slug>`). Otherwise it keeps the worktree and the branch, lists the reasons, and writes one `recovery` decision line with `log_once`.
- Question 3 (time limit and cut length): a `running` task has "no sign of life" after `side.STALE_S = 6900` seconds, the default of `flow next --timeout` (the flow wait setting). A test pins the constant to that parser default. The last sign is the newest of `started` and the mtime of the files in `side/<id>/`. `side show` cuts the text at `side.SHOW_CHARS = 4000` characters. Story 4 uses `side.stale` for the recovery item.

### Decisions of this plan
- Ids are `s<N>`, counted per flow under `side.lock`.
- The record is written before the work place is made (state `starting`), then flips to `running`. A kill in between leaves no orphan worktree without a record. `flow stop` marks `starting` and `running` tasks `stopped`; `done` then closes it and `clean` removes any worktree.
- States: `starting`, `running`, `ended`, `done`, `stopped`. Only a `done` task is cleaned.
- `start` stores a hash of `worktree.dirty_snapshot` of the flow repository (runner folders left out). `done` compares and sets the flag `checkout_changed`; the output then holds one fixed warning line. It never blocks. `start` takes the reference status (this is its "compare" input).
- `start` refuses a brief that is empty, over 20,000 characters, holds a NUL character, a secret value or a secret key name (same checks as `changes.check_text`: `ini.names_secret`, `decidejob.secret_in`, `decidejob.known_secrets`). It copies the brief to `side/<id>/brief.md`.
- `done --result-file FILE` writes the final message of a subagent that could not write the result file (epic "Who ends a side task"). It scans the text like `show` and refuses a secret. It makes a `running` task `ended` first. Without it, `done` on a `running` task is refused.
- The sibling folder is `<parent of repo>/<repo name>-side-<id>`. A taken name gets `-2`, `-3` like `steps.add_worktree`. A taken branch name is an error.
- `--dir` refuses a path that is, is inside, or holds the state folder, the checkout of the flow, or the epic, story or run worktree of any active flow. `--repo` must be the top folder of a Git work tree outside the state folder and not a worktree of an active flow, except the checkout of the flow itself (the default).
- The driver never deletes `side.json` or `side/<id>/`, so no `common.on_removed` call is needed. `side.py` calls `common.on_missing(folder)` when `flow.json` is missing (like `changes.lines`). Only `side.json` is mirrored; the brief and the result stay in the state folder.
- Plugin version stays 2.4.0 (epic decision, question 1). Do not raise it. `tests/test_release_versions.py` and `scripts/validate_plugins.py` must stay green.

## Context
- Files involved: new `cli/autopilot_driver/side.py`, `sideplace.py`, `sidecli.py`; modify `cleanup.py`, `flowcmd.py`, `mirror.py`, `cli.py`; docs `plugin/skills/autopilot/references/driver.md`, `plugin/README.md`; tests `tests/test_plugin_contract.py`, `tests/test_autopilot_layout.py`, `tests/test_autopilot_mirror.py`, new `tests/test_autopilot_side.py`, `tests/test_autopilot_side_place.py`, `tests/test_autopilot_side_clean.py`.
- Related patterns: `changes.py` and `changecli.py` (a flow record, a parser group `add_parsers(sub)`, `run_flow_command`, one JSON line, no text except in `show`); `cleanup.remove_work`, `folder_blockers`, `log_once` (clean-up checks); `steps.add_worktree`; `worktree.dirty_snapshot`, `without_runner`, `worktree_of`; `layout.inside`; `simplestory.run_folder`.
- Rules from AGENTS.md: write state only through `common.atomic_write`, `write_json`, `append_jsonl`, `make_dirs`; add each module to the Code Layout diagram and table of `driver.md` at its import level (side above sideplace; `cleanup`, `flowcmd` and `sidecli` above side; no import cycle, so `side` never imports `cleanup`); add `side.json` to `mirror.MIRRORED`; a module has at most 600 lines; Python 3.9 syntax; standard library only; add a CONTRACT entry for each `AP side` use in `driver.md`; no `AP side` command makes a network call or starts a program of the repository.
- Dependencies: story 1 is merged. No new external dependency.

## Development Approach
- **Testing approach**: Regular (code first, then tests).
- Complete each task fully before moving to the next.
- **Test isolation rule for every task**: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. Each test module imports `tests/autopilot_fence.py` first. A shell command that runs the driver sets `AUTOPILOT_STATE_DIR`, `HOME`, `AUTOPILOT_MIRROR_FENCE`, `AUTOPILOT_WATCHDOG=off`, `AUTOPILOT_WAKE=off` and `AUTOPILOT_NET_CHECK=on` to values below its own temp folder. A test starts no conductor: it makes the flow in-process with `flows.start_flow`.
- Fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/` with one line in `docs/backlog/README.md`; do not fix it.
- After each task run only the test files of the changed modules (`python3 -m unittest tests.test_<module>`). Run the unit run (`python3 scripts/run_tests.py`) once in the last task. Do not run `--all` or `--integration`.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests of the changed modules must pass before the next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: The work place checks and the worktree (`sideplace.py`)

**Files:**
- Create: `cli/autopilot_driver/sideplace.py`
- Create: `tests/test_autopilot_side_place.py`

- [x] `protected(flow)`: the folders that `--dir` and `--repo` refuse: the state root, `repo` of the flow, and the epic worktree, each step worktree and the run path of every active flow in the state root (read `flow.json` files; skip `done`, `stopping` and `stopped`)
- [x] `check_dir(flow, path)`: absolute, an existing folder, and no folder of `protected` is equal to it, inside it or above it (use `layout.inside` both ways); one fixed error per refusal, naming the path
- [x] `check_repo(flow, path)`: absolute, the top folder of a Git work tree, outside the state folder, not a worktree of an active flow (the checkout of the flow is allowed)
- [x] `resolve_base(repo, base, default)`: default is the base branch of the flow for the flow repository and `HEAD` for another repository; `git rev-parse --verify <ref>^{commit}`; returns the ref name and the sha
- [x] `make_worktree(repo, branch, base_sha)`: sibling path `<parent>/<repo>-side-<id>` with a `-2`, `-3` suffix when taken; `git worktree add -b side/<flow>-<id>`; error when the branch exists; no start of a program of the repository (built as `make_worktree(repo, flow, sid, base_sha)` returning `{path, branch}`, because the folder name needs the id; `branch_name(flow, sid)` gives the branch)
- [x] `unique_commits(repo, branch)`: the number of commits that no other branch holds (`git rev-list --count <branch> --not --exclude=refs/heads/<branch> --branches --remotes`) (built as `unique_commits(repo, branch, tip=None)`: `tip` is the commit that the caller read, and `branch_tip(repo, branch)` reads it; the form `--exclude=<branch>` is tested against the wrong `--exclude=refs/heads/<branch>`)
- [x] tests (own `mktemp -d`, real Git): each refusal of `check_dir` (state folder, flow checkout, a story worktree, a run worktree, a parent of the checkout, a file, a relative path); `--dir` outside Git passes; `check_repo` refusals; `resolve_base` for a branch, a bad ref and another repository; `make_worktree` names, suffix and branch clash; `unique_commits` for a branch with no commit, a commit held by another branch, and a commit held by no other branch
- [x] run `python3 -m unittest tests.test_autopilot_side_place` - must pass before task 2

### Task 2: The side record and its commands (`side.py`, mirror)

**Files:**
- Create: `cli/autopilot_driver/side.py`
- Modify: `cli/autopilot_driver/mirror.py` (add `side.json` to the `flows` files of `MIRRORED`)
- Create: `tests/test_autopilot_side.py`
- Modify: `tests/test_autopilot_mirror.py` (the mirrored file list)

- [x] record `flows/<flow>/side.json`: `{"tasks": {"s1": {id, state, work: {kind, path, repo, base, base_sha, branch}, route: {host}, started, ended, done, result_size, secret, checkout_state, checkout_changed, cleaned}}}`; only ids, fixed words, numbers, hashes and paths; written under `side.lock` with `common.write_json`; `common.on_missing(folder)` when `flow.json` is missing; a lost state folder comes back from the mirror
- [x] `start(flow, brief_text, host, worktree, repo, base, dir_)`: check the flow (`flows.require_flow`; refuse a stopping, stopped, done or pending flow), the options (`--repo` and `--base` need `--worktree`; `--worktree` and `--dir` exclude each other), the brief; write the task as `starting`; make `side/<id>/`, write `brief.md`; make the work place (Task 1); flip to `running`; `common.crash_point('side.placed')` between the work place and the flip, outside the `try` of the rollback; roll the record back only when making the work place fails (catch `FlowError` and `OSError` from the work place step only, and nothing from the crash point or the flip); return id, state, `result_file` (absolute), `brief_file`, `work`, `route`, and the fixed checkout line when needed
- [x] `refresh(flow)`: a `running` task with a non-empty `result.txt` whose mtime is at least `side.QUIET_S = 5` seconds old becomes `ended` (records `ended` and `result_size`), so `show` does not read a result that the subagent still writes; a newer file keeps the task `running` and the next `refresh` retries; a `starting`, `done` or `stopped` task stays. Story 4 will call it from `flow next` and `flow status`
- [x] `show(flow, id)`: refresh; refuse a task with no result file ("no result yet"); read at most 1 MB, decode UTF-8 with replace; scan (`ini.names_secret`, `decidejob.secret_in`); record `secret` and `result_size`; a result with a secret prints `{secret: true}` and no text; otherwise `text` cut at `SHOW_CHARS = 4000` with the fixed marker ` ... (cut)` and `cut: true`
- [x] `done(flow, id, result_file=None)`: from `ended` or `stopped` to `done`; from `running` only with `--result-file` (scan it, refuse a secret, write `result.txt`, then `ended`, then `done`); `done` again gives `already`; compare the status of the flow checkout and set `checkout_changed`; the output holds the fixed warning line `the status of the flow checkout changed since the task started: check it` when set; keep the worktree
- [x] `list_tasks(flow)`: refresh, then each task with fixed fields (no text), oldest first; `stale(task, now)` with `STALE_S = 6900` and the last sign of life
- [x] `mark_stopped(flow)`: every `starting` or `running` task becomes `stopped` (with `ended` time); a stopped task keeps its result file readable
- [x] tests: the full state machine; no `side.json` field holds the brief or the result (assert unique words of a brief and a result never appear in `side.json`, the mirror copy or the output of `list`); brief refusals (empty, long, NUL, secret value, secret key name) write nothing; a result with a secret is not printed and sets the flag; the cut at 4000; `done --result-file`; `STALE_S` equals the default of `flow next --timeout` in the parser; the mirror restores `side.json`; the kill between the work place and the flip (patch `common.crash_point` to raise a `BaseException` subclass of the test, which the rollback does not catch, like the kill tests do) leaves a `starting` task with its worktree that `flow stop`, `done` and `clean` handle; a failing work place (a taken branch) does roll the record back and leaves no `starting` task; a task becomes `ended` only when `result.txt` is older than `QUIET_S` (set the mtime with `os.utime`)
- [x] run `python3 -m unittest tests.test_autopilot_side tests.test_autopilot_mirror` - must pass before task 3

### Task 3: The commands, `flow stop` and the clean-up

**Files:**
- Create: `cli/autopilot_driver/sidecli.py`
- Modify: `cli/autopilot_driver/cli.py` (call `sidecli.add_parsers(sub)`)
- Modify: `cli/autopilot_driver/flowcmd.py` (`stop_flow` calls `side.mark_stopped`)
- Modify: `cli/autopilot_driver/cleanup.py` (`remove_side`, `clean_sides`, `clean_flow`)
- Create: `tests/test_autopilot_side_clean.py`

- [x] `sidecli.add_parsers`: group `side` with `start --flow F --brief-file FILE --host {claude,codex} [--worktree [--repo PATH] [--base REF] | --dir PATH]`, `show --flow F --id S`, `done --flow F --id S [--result-file FILE]`, `list --flow F`, `clean --flow F --id S` (`clean` calls `cleanup.clean_side(flow, sid)`: it refuses a task that is not `done`, answers "nothing to remove" for kind `none` or `dir`, and else runs `remove_side` under `git_lock`); each prints one JSON line through `flows.run_flow_command`; only `show` prints result text; a wrong call writes nothing and exits 1 with one JSON error line; use a `description` and no `help` on the group like `changecli` (the top help test)
- [x] `cleanup.remove_side(flow, task)`: only a `done` task of kind `worktree`; reasons from `folder_blockers` (dirty, live session, the command runs inside it), the folder is the checkout of the flow, the folder does not have the branch checked out, and `unique_commits > 0` (no check of `worktree.branch_owner`: `make_worktree` never sets that key, and `unique_commits` already guards the branch); a worktree folder that someone deleted by hand is not a reason: run `git worktree prune` in the repository (like `remove_work`) and go on to the branch step; with a reason keep everything, `log_once` one `recovery` line, return `{removed, done, worktree, branch, local_branch, kept}`; otherwise `git worktree remove` (no `--force`), `common.crash_point('cleanup.side-removed')`, then `git update-ref -d refs/heads/<branch> <sha>` with the sha that the `unique_commits` check read (Git fails the delete when the tip moved, so there is no race; keep the branch and list the reason then); record `cleaned` (a time) and `worktree_removed` in the task through `side.update_task`. (Built: the prune of a hand-deleted folder runs before the checks, so the branch step sees only the branch reasons.) A second run after a kill finishes the job. A task of kind `none` or `dir` is never touched: `clean` answers "nothing to remove"
- [x] `cleanup.clean_sides(flow)` removes the worktrees of all `done` tasks under `git_lock(flow)`; `clean_flow` runs it first and adds `side` to its result when the flow has tasks. If the run part of `clean_flow` raises a `FlowError` and the flow has side tasks, return the side result with `run_error` (exit code 0); with no side tasks the error stays as today
- [x] `stop_flow` calls `side.mark_stopped(flow)` after the state change (for both `--after-task` and the stop at once); it does not stop the subagent
- [x] tests: `clean` removes a clean `done` worktree and its branch; a dirty worktree, an untracked file, a branch with a commit that no other branch holds, a live-session folder, and a branch that moved (a commit made after the check, tested with a patched `unique_commits` that commits) keep the branch and list the reason; a worktree folder deleted by hand is pruned and its branch removed when it has no unique commit, and kept when it has one; a branch merged into another branch is removed; a `none` task and a `--dir` folder are never touched (a marker file in the `--dir` folder survives `clean` and `clean_flow`); a `running` or `ended` task is refused by `clean`; a kill after the worktree removal is finished by a second `clean`; `flow stop` marks `running` tasks `stopped`; `flow cleanup` of a flow with no run still cleans the side worktrees
- [x] run `python3 -m unittest tests.test_autopilot_side_clean tests.test_autopilot_flowcmd` - must pass before task 4

### Task 4: The scenario of the story (done-when test)

**Files:**
- Modify: `tests/test_autopilot_side.py` (or a new `tests/test_autopilot_side_scenario.py`)

- [x] one test in a new `mktemp -d` folder: a flow in repository A with a branch `other`, a story worktree and a run worktree (made with Git, files of a run in them); a second repository B; a folder outside Git
- [x] start four tasks through the CLI (`cli.main` with a temp state folder): no work place; `--worktree --base other`; `--worktree --repo B`; `--dir` on the folder outside Git; check the printed result file and work place of each
- [x] check that the task with no work place made no worktree and no branch (`git worktree list` and `git branch` equal their old lists in A)
- [x] write each result file; `list` shows each task `ended` with no text; `show` and `done` each; `clean` the worktrees; check the worktrees and branches `side/<flow>-<id>` are gone, the `--dir` folder is untouched, and the files and worktrees of the run and of the story (hash of each file, `git status`, `git worktree list`) did not change
- [x] `--dir` refuses the run worktree, a story worktree and the checkout of the flow; a result with a secret is not printed; a dirty worktree and an unmerged branch survive `clean_flow`; the strings of the brief and the result appear in no state file except `brief.md` and `result.txt`
- [x] run `python3 -m unittest tests.test_autopilot_side tests.test_autopilot_side_place tests.test_autopilot_side_clean` - must pass before task 5

### Task 5: Documents, contract and layout tests

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `plugin/README.md`
- Modify: `tests/test_plugin_contract.py`
- Modify: `tests/test_autopilot_layout.py`

- [x] `driver.md`: add the five `side` rows to the command table; a section "Side Work" with the record fields, the states, the result file rule, the work places and their refusals, the checkout warning, `STALE_S`, `QUIET_S`, `SHOW_CHARS`, the clean-up rule for a branch, the answers to questions 2 and 3; update "Clean-up of Merged Work" (side worktrees, `side clean`), the State Mirror table (`side.json`), the `flow stop` text and the Code Layout diagram and table (`side`, `sideplace`, `sidecli` at the right import level)
- [x] `plugin/README.md`: add the three modules to the Code Layout table
- [x] `tests/test_plugin_contract.py`: add `('side', ...)` entries for each `AP side` command that `driver.md` names, with its options and output fields, in `CONTRACT`. A `run` entry also needs the command in `RUN_COMMANDS` and an `ap_step` in `STEPS`; a `parse` entry for a command in `RUN_COMMANDS` is refused. Use `run` for `start`, `show`, `done`, `list` and `clean`: add the five `ap_step` calls to `STEPS` in this order `start`, `list`, `show`, `done`, `clean`, all before the `('flow', 'stop')` step, and add a `before` hook on `show` that writes `side/<id>/result.txt` of the task that `start` made (with its mtime older than `QUIET_S`). Where one command cannot run in the scene, use `parse` with a reason and keep it out of `RUN_COMMANDS`
- [x] `tests/test_autopilot_layout.py`: add `side` to `GROUPS`
- [x] do not change a plugin version file; run `python3 -m unittest tests.test_plugin_contract tests.test_autopilot_layout tests.test_release_versions tests.test_agents_md` and `python3 scripts/validate_plugins.py`

### Task 6: Verify acceptance criteria

- [x] run the unit run: `python3 scripts/run_tests.py` (98 of 99 files pass, all the side, layout, agents and release-version files among them; the one failure is `test_plugin_calls_cli.Hook.test_the_real_cli_answers_through_the_hook`, which fails only under a machine load of 16 to 30 because the finder gives `--version` 4 seconds, passes alone, and is already in the backlog (items 67 and 68))
- [x] run `python3 scripts/trace_home_reads.py` only if a test fence or a config reader changed (skipped - no fence, `temp_home` or config reader changed in this story)
- [x] check each "Done when" item of the story against the tests (four work places, result files, list, clean, no touch of run files and worktrees, no worktree for none, refused `--dir`, no clean of `--dir`, a secret not printed, dirty and unmerged kept, no free text in `side.json`) (all in `tests/test_autopilot_side_scenario.py`, `test_autopilot_side_clean.py` and `test_autopilot_side.py`)
- [x] check that every new module is at most 600 lines and parses as Python 3.9 (`tests/test_autopilot_layout.py`) (`side.py` 452, `sideplace.py` 167, `sidecli.py` 103 lines; the layout test passes)
- [x] record any other real issue as one file in `docs/backlog/` with one index line (none new: the only issue seen is the known load flake that the backlog already holds)

### Task 7: Update documentation

- [x] update `AGENTS.md` with one rule for `autopilot_driver/`: the side record holds no free text, `done` keeps a side worktree, and only `remove_side` (checks of `folder_blockers` and `unique_commits`) removes it; a path that reads `side.json` calls `common.on_missing` first (one rule after the SIMPLE flow rule; the path reads through `side.tasks_of`, which calls `common.on_missing`)
- [x] update `README.md` only if the overview lists commands (checked: it lists install, setup and the terminal start only, no driver command set; skipped - no change needed)

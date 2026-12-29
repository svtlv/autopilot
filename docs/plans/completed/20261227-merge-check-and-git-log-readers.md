# Merge check and git log readers

## Overview

This plan is Story 6 of the epic `docs/designs/completed/20261227-resume-a-stopped-flow-with-one-final-pull-request.md`. It fixes two backlog items.

1. `publish` saves the readiness of the published commit in the story record. `design merge` then takes a stopped story that is ready.
2. Each `git log` call that the driver parses passes `--no-show-signature`.

```
publish ──► story record: published_ready = {sha, reasons}
                                 │
design merge (run is stopped) ───┤
                                 ├─ sha = published_sha and reasons = []  ──► merge
                                 ├─ reasons not empty  ──► error: resume, then publish
                                 └─ no record or other sha  ──► error: publish again
```
**Note:** the merge check reads the checks of the driver. It does not read the draft state of the request. A `done` run has the same check as before.

Choices of this plan:

- The new story field is `published_ready`, with the keys `sha` and `reasons`.
- `--draft` is a draft reason, because `publish` already lists it in `draft_reasons`.
- A resume makes a new run session. So the error names the session that `resume` prints.
- `git reflog show` and `git show` of a commit also print signature lines. They get the same option.
- The change of `driver.md` is a change in `plugin/`. So the plan raises the plugin version.

## Context

- Files involved:
  - `cli/autopilot_driver/publish.py`: `push_run`, function `record`; `backlog_commit`
  - `cli/autopilot_driver/epicmerge.py`: `check_run`, `trailer_commit`, `merge_point`
  - `cli/autopilot_driver/readiness.py`: `draft_reasons` (read only)
  - `cli/autopilot_driver/steps.py`, `rebuild.py`, `changerun.py`, `report.py`, `place.py`, `supervisor/progress.py`: git log readers
  - `tests/test_autopilot_steps.py`: `EpicRepo`, the fake `gh`, the class `Merge`
  - `docs/backlog/README.md` and the two items
  - `plugin/skills/autopilot/references/driver.md`, the plugin manifests, each `SKILL.md`, `plugin/README.md`, `README.md`
- Related patterns:
  - `epicsync.base_merges` already passes `--no-show-signature`.
  - `test_a_merge_with_a_signature_counts_when_git_shows_signatures` in `tests/test_autopilot_conductor_epic.py` makes a false SSH signature with `git hash-object`. It needs no key and starts no program.
- Dependencies: none.

## Development Approach

- **Testing approach**: Regular (code first, then tests)
- Complete each task fully before the next task.
- **Rule for every task:** a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A test that needs a changed story record changes a copy in memory. It does not edit a flow file.
- Fix a small issue inside the scope of this plan now. Record any other real issue as one file in `docs/backlog/` with one line in `docs/backlog/README.md`. Do not fix it.
- **CRITICAL: every task that changes code MUST include new or updated tests**
- **CRITICAL: all tests must pass before the next task starts**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: `publish` saves the readiness of the published commit

**Files:**
- Modify: `cli/autopilot_driver/publish.py`
- Modify: `tests/test_autopilot_steps.py`

Follow the rule for every task in "Development Approach".

- [x] In `record` of `push_run`, add `published_ready={'sha': out['published_sha'], 'reasons': reasons}` to the `record_step` call of a story. Write it in the same call as `published_status`.
- [x] Take the value from the `reasons` list of the publish. Do not read `pr['draft']`.
- [x] Add a test: a publish of a `done` story records the pushed commit and an empty list.
- [x] Add a test: a publish of a `stopped` story with an open box records the reason.
- [x] Run `python3 -m unittest tests.test_autopilot_steps` - must pass before task 2

### Task 2: `design merge` takes a ready stopped story

**Files:**
- Modify: `cli/autopilot_driver/epicmerge.py`
- Modify: `tests/test_autopilot_steps.py`
- Modify: `AGENTS.md`, `docs/backlog/README.md`
- Delete: `docs/backlog/20261206-autopilot-design-merge-stopped-story.md`

Follow the rule for every task in "Development Approach".

- [x] In `check_run`, accept the run status `done` or `stopped`. Keep the present error for each other status.
- [x] Require that `(published_session, published_status)` equals the newest session and its status.
- [x] For a `stopped` run, require that `published_ready['sha']` equals `published_sha`. With no record or another commit, the error tells the user to run `publish <session> --step <sid>` again.
- [x] For a `stopped` run with reasons, the error lists them and gives the steps: `resume <session>`, wait for `done`, `publish <the new session> --step <sid>`, then `design merge <sid> --flow <flow>`.
- [x] Permit the `nothing_new` exception only for a `done` run. A `stopped` run gets the publish checks and the readiness check, also in the retry of an interrupted merge.
- [x] Update the docstring of `check_run`.
- [x] Add a test: a stopped story with a ready request merges. The test writes a committed plan with ticked boxes and a finished review line in `output.log`.
- [x] Add a test: a stopped story with a draft request is refused, and the error names `resume` and `publish`.
- [x] Add a test: a stopped story with a ready request on a host with no drafts is refused. Use `FAKE_NO_DRAFTS` and `conductpush.publish_story(..., at_end=True)`.
- [x] Add a test: call `check_run` with an in-memory story record of an older version (no `published_ready`). It is refused. The record of a new `publish` then passes.
- [x] Add a test: call `check_run` with an in-memory story record that has empty `reasons` and a `sha` other than `published_sha`. The error of `design merge` requires a new `publish`.
- [x] Add one rule to `AGENTS.md`: `design merge` reads the readiness of a stopped story from `published_ready`, never from the draft state of the request.
- [x] Remove the backlog item and its line in `docs/backlog/README.md` in the commit of this task.
- [x] Run `python3 -m unittest tests.test_autopilot_steps` - must pass before task 3

### Task 3: Git log readers ignore signature lines

**Files:**
- Modify: `cli/autopilot_driver/steps.py`, `publish.py`, `epicmerge.py`, `rebuild.py`, `changerun.py`, `report.py`, `place.py`, `supervisor/progress.py`
- Modify: `tests/test_autopilot_steps.py`
- Modify: `AGENTS.md`, `docs/backlog/README.md`
- Delete: `docs/backlog/20261224-autopilot-git-log-readers-and-show-signature.md`

Follow the rule for every task in "Development Approach".

- [x] Add `--no-show-signature` to each `git log` call that the driver parses: `steps.commit_on`, `publish.backlog_commit`, `epicmerge.trailer_commit`, `epicmerge.merge_point`, `rebuild.merge_commits`, `changerun.made_before`, `progress.new_commits` and `report.git_summary`.
- [x] Add the same option to the `git reflog show` call of `place.run_work`.
- [x] Add the same option to the `git show` calls of a commit: `publish.backlog_commit` and `progress.commit_changes`. Do not change the `git show <ref>:<path>` calls.
- [x] Search `cli/autopilot_driver/` again for `'log'`, `'reflog'` and `'show'` to find a missed reader.
- [x] Add a test with `log.showSignature=true` and signed commits (false SSH signature). First assert that plain `git log` prints an extra line.
- [x] In the test, check `commit_on`, `merge_point`, `trailer_commit`, `backlog_commit` and `rebuild.merge_commits`.
- [x] Add one rule to `AGENTS.md`: each new `git log`, `git reflog show` or `git show` of a commit that the driver parses passes `--no-show-signature`.
- [x] Remove the backlog item and its line in `docs/backlog/README.md` in the commit of this task.
- [x] Run `python3 -m unittest tests.test_autopilot_steps tests.test_autopilot_change_run tests.test_autopilot_conductor_epic tests.test_autopilot` - must pass before task 4

### Task 4: Verify acceptance criteria

Follow the rule for every task in "Development Approach".

- [x] Verify that the two backlog files and their index lines are gone.
- [x] Verify that each of the four merge cases has a passing test.
- [x] Run `python3 scripts/run_tests.py` one time (the unit run).
- [x] Run `python3 -m unittest tests.test_autopilot_steps` (the integration file of the merge check).
- [x] Do not run `--all` or `--integration`. CI runs the full suite on the pull request.

### Task 5: Update documentation

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, `plugin/skills/*/SKILL.md`, `plugin/README.md`, `README.md`

Follow the rule for every task in "Development Approach".

- [x] In the `publish` row of `driver.md`, add `published_ready` to the recorded story fields.
- [x] In the `design merge` row, describe the stopped story, the two errors and their steps. Say that this needs CLI 1.3.0; an older CLI refuses each stopped story.
- [x] In the same row, tell the reader to run `AP --version` before the `design merge` of a stopped story. For a version older than 1.3.0, give the upgrade step of `plugin/skills/autopilot-setup/references/install.md` and do not merge until the upgrade is done.
- [x] Raise the plugin version to the next free number (2.15.0 if no other story merged first) in both manifests, each `SKILL.md` and the table of `README.md`.
- [x] Update the section "What Is New" and the status line of `plugin/README.md` for the new version.
- [x] Do not change `plugin/scripts/cli-versions.json`, `cli/autopilot_driver/data/VERSION` or `docs/releases/`. Story 7 owns them.
- [x] Run `python3 scripts/validate_plugins.py` and `python3 -m unittest tests.test_plugin_contract` - must pass

Note: the contract test reported `AP --version` as an unknown command. This task also changes the scanner in `tests/test_plugin_contract.py`.

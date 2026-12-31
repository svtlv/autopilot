# Skip a limited Codex review

## Overview

The driver ends an external review that stops on a Codex usage limit. The run then continues with no external review. Source: Story 2 of `docs/designs/completed/20261229-let-autopilot-do-all-the-work-of-a-flow.md`.

| Codex limit in the external review | `rule: skip-review` | Today | After this plan |
|---|---|---|---|
| Reset before the end of `usage_wait` | on | The run waits | The review ends at once |
| Reset before the end of `usage_wait` | off | The run waits | No change |
| Reset after the end of `usage_wait` | on | The run fails, then a new run has no review | The same run continues with no review |
| Reset after the end of `usage_wait` | off | The run fails, then a question | The same run continues with no review |
| A Claude limit in the review phase | on or off | With the rule, a long limit skips the review | The review is never skipped |

A limit reaches the driver in one of two ways. The table applies to both.

| Runner setting | Runner line | What the runner does | How the driver skips |
|---|---|---|---|
| It waits on a limit | `rate limit detected: "..." in codex output, waiting ...` | It waits in place | SIGQUIT (Windows: restart) |
| `wait_on_limit = 0` | `error: detected "..." in codex output` | It ends | It starts the runner again with no review |

```
runner line names the tool: the wait line or the error line
        │
        ▼
run session, external review phase, tool is codex?  ── no ──► wait as today
        │ yes
        ▼
rule skip-review on, or reset after usage_wait?     ── no ──► wait as today
        │ yes
        ▼
skip_external ──► the run continues with no review ──► record `no_review`
```
**Note:** only the supervisor makes this choice. No model and no question take part.

## Settled Questions

| # | Question | Answer |
|---|---|---|
| 3 | How does the driver end a runner that waits in place? | With `break_external_review`, as `skip-review` does. It sends SIGQUIT. On Windows, it restarts the run with `--external-review-tool=none`. The runner source confirms that SIGQUIT ends the limit wait of the review loop. |
| 4 | Which limit text counts as a Codex review limit? | Only a limit in the external review phase whose runner line names `codex`. Two runner lines name the tool: the wait line (`LIMIT_WAIT_RE`, group 2) and the error line `error: detected "..." in codex output`. |

- Question 4: the error line extends the proposed default of the design. Without it, a runner with `wait_on_limit = 0` never skips.
- The runner prints the error line also for errors that are no limit. So the line counts only when its text is also limit text (`LIMIT_LINE_RE` or `STRONG_LIMIT_RE`).
- A Codex limit with no known reset that still holds at the end of `usage_wait` also skips the review.
- Question 4: `429 Too Many Requests` and `Selected model is at capacity` are short errors, not usage limits. So the rule does not end the review at once for them. They count only when the limit is late.
- A limit is late when its known reset is after the end of `usage_wait`. With no known reset, it is late at the end of `usage_wait`. A run with no restart left is not late for this reason.

## Context

- Files involved:
  - `cli/autopilot_driver/supervisor/`: `limits.py`, `core.py`, `scan.py`, `prompts.py`, `restore.py`
  - `cli/autopilot_driver/`: `patterns.py`, `conductfail.py`, `conductstory.py`, `conductsimple.py`, `conductrules.py`, `report.py`, `reportfacts.py`, `termreport.py`
  - `plugin/skills/autopilot/references/`: `driver.md`, `limits.md`, `reviews.md`, `report.md`, `recovery.md`
- Related patterns: `break_external_review` and `skip_external` of the supervisor. The fake runners of `UsageCase` and `InPlace` in `tests/test_autopilot_waits.py`.
- Dependencies, from the runner (ralphex.windows):
  - It prints `external review disabled, skipping...` when a run has no external review. This also occurs with the Codex executor.
  - With no wait on a limit, it prints the error line, then `run 'codex /status' for more information`. Its last line is `error: runner: ... detected limit pattern: "..."`. Then it ends.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task fully before the next task.
- A test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Fix a small issue inside the scope of this plan now. Record any other real issue as one file in `docs/backlog/`, with one index line. Do not fix it.
- Keep the driver compatible with Python 3.9. Use only the standard library.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all tests must pass before the next task starts.**

## Validation Commands

- `python3 scripts/run_tests.py`

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: End a limited Codex review in the supervisor

**Files:**
- Modify: `cli/autopilot_driver/supervisor/limits.py`
- Modify: `cli/autopilot_driver/patterns.py`
- Modify: `cli/autopilot_driver/conductrules.py` (docstring only)
- Modify: `tests/test_autopilot_waits.py`

- [x] In `patterns.py`, add `LIMIT_ERROR_RE` for `error: detected "..." in X output`. It matches only at the start of a line. Group 1 is the pattern and group 2 is the tool, as in `LIMIT_WAIT_RE`.
- [x] In `patterns.py`, add `TRANSIENT_LIMIT_RE` for `429 Too Many Requests` and `at capacity`.
- [x] In `scan_limit`, save the tool and the current phase in the episode (`limit['tool']`, `limit['phase']`) when the wait line comes.
- [x] In `scan_limit`, save the same two values and `limit['pattern']` when a limit line matches `LIMIT_ERROR_RE`. Do this also when no wait line came before. The newest line wins.
- [x] Add `review_skip_reason(limit, late)`. It returns a reason only when all of these are true: the session kind is `run`, `limit['tool']` is `codex`, and `limit['phase']` is `external review`. Also, `late` is true, or `conductrules.skip_review(flow)` is true and `limit['pattern']` does not match `TRANSIENT_LIMIT_RE`.
- [x] Define `late` one time for all callers: `reset > end`, or `now() >= end` with no known reset. No restart left (`no_try`) is not `late`.
- [x] Add `skip_limited_review(limit, reason)`. It sets `skip_external` and `no_review`, clears `limit`, calls `forget_loss('usage')` and logs one `recovery` decision.
- [x] In `end_waiting_runner`, call these two before the condition `now() >= end` / `reset > end`, else a short limit never skips. On a skip, call `break_external_review` and return. Skip only while the current phase is `external review`.
- [x] In `wait_out_limit` (the runner ended), skip and return True before the wait or the failure. Emit the event `review-skipped` with `how` (else `events.py` prints `External review skipped (None).`).
- [x] In `wait_restored_limit`, do the same check before the rest of the wait and before `give_up_limit`.
- [x] Add fake runner tests with the wait line: a short limit with the rule, and a long limit with no rule. Add a long limit with no known reset.
- [x] Add fake runner tests with no wait line. The runner prints the error line, the help line and the last `error: runner:` line, then ends. Test with the rule, and with a long limit and no rule. In both, the next attempt has `skip_external`. Fake `wakeplan.disk_reset` for the reset time.
- [x] Add tests that never skip, each with the rule: a Claude wait line and a Claude error line in the review phase. Add one test: a short Codex limit with no rule waits.
- [x] Add a test: a later run after the reset has no `skip_external` and uses the reviewer.
- [x] Add a test for the Windows restart form (fake `common.WINDOWS` and `common.kill_tree`).
- [x] Add a test of a kill and its recovery: the rule arrives during a wait, then a new supervisor skips the review.
- [x] Add a test: a short `429 Too Many Requests` or capacity error with the rule waits.
- [x] Run `python3 -m unittest tests.test_autopilot_waits tests.test_autopilot` and `python3 scripts/run_tests.py`. They must pass before task 2. (All tests pass. The unit run exits 1 only for the process limit of two flow test files, which the last commit has too: see `docs/backlog/20261229-unit-run-process-limit-flow-tests.md`.)

### Task 2: Record each run with no external review and give it in `AP report`

**Files:**
- Modify: `cli/autopilot_driver/supervisor/scan.py`, `prompts.py`, `core.py`, `restore.py`
- Modify: `cli/autopilot_driver/report.py`, `reportfacts.py`, `termreport.py`
- Modify: `tests/test_autopilot_report.py`, `tests/test_autopilot_waits.py`

- [x] In `scan_line`, for a `run` session, set `no_review` on the exact line `external review disabled, skipping...`.
- [x] Set `no_review` also for `AP skip-review` (`prompts.py`) and for the restart after a Codex failure (`core.py`). Keep the first reason. (The state key `external_over` marks a review that ended: a later skip or runner line sets nothing.)
- [x] Add `no_review` to `RESTORED_KEYS`.
- [x] In `session_report` (`report.py`), add `no_review` from the state and `story` from the step of the meta to the entry.
- [x] Add `reportfacts.unreviewed`, a pure function of the session entries. It returns `{session, story, reason}` for each run session with `no_review`.
- [x] In `report_data`, call `unreviewed` and put the result in the field `no_external_review`.
- [x] In `termreport.session_line`, add `no external review: <reason>`.
- [x] Add tests: the report lists a limited run and a run with the runner line. It does not list a run with a review.
- [x] Run `python3 -m unittest tests.test_autopilot_report tests.test_autopilot_waits tests.test_autopilot_termwatch` and `python3 scripts/run_tests.py`. They must pass before task 3. (All tests pass. The unit run exits 1 only for the known process limit: see `docs/backlog/20261229-unit-run-process-limit-flow-tests.md`.)

### Task 3: Remove the old limit rule of the conductor

The supervisor now acts before a run fails, with a wait line or with no wait line. The old rule in the conductor has no more use. It can also skip a review after a Claude limit.

**Files:**
- Modify: `cli/autopilot_driver/conductfail.py`, `conductstory.py`, `conductsimple.py`, `conductheal.py`
- Modify: `tests/test_autopilot_conductor_fail.py`

- [x] Remove `limit_rule`, its call and the `restart` argument of `handle` and `watch_run`. Remove `conductsimple.start_again` if it has no other caller.
- [x] Keep the record field `limit_rule`, `sessions.limit_run` and `recover_run`. A flow from an older CLI can hold such a run.
- [x] In `recover_run`, use `sessions.NO_REVIEW` in place of `conductfail.NO_REVIEW`. Then remove the unused import from `conductfail`.
- [x] Correct the module docstrings that name the limit rule.
- [x] Replace the `LimitRule` tests: a failed run on a long limit, also with the rule, gets the `run-failed` decision and no new run.
- [x] Run `python3 -m unittest tests.test_autopilot_conductor_fail tests.test_autopilot_conductor_story tests.test_autopilot_conductor_simple tests.test_autopilot_flow_resume` and `python3 scripts/run_tests.py`. They must pass before task 4. (All tests pass. The unit run exits 1 only for the known process limit: see `docs/backlog/20261229-unit-run-process-limit-flow-tests.md`.)

### Task 4: Update the documents and remove the backlog item

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`, `limits.md`, `reviews.md`, `report.md`, `recovery.md`
- Modify: `plugin/README.md`, `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`, `README.md`
- Modify: `AGENTS.md`, `docs/backlog/README.md`, `docs/backlog/20261229-autopilot-chat-is-only-a-relay.md`
- Delete: `docs/backlog/20261225-autopilot-review-with-claude-when-codex-is-limited.md`

- [x] `driver.md`: correct the rules table, the failed run table, the state keys, the `report` row and the module table rows. Name both runner lines.
- [x] `limits.md` and `reviews.md`: give the new behavior for CLI 1.4.0 in "Long Limits" and in "External Code Review".
- [x] `recovery.md`: in the row for category `limit`, correct the choice "skip the limited external review". The driver now does this for Codex.
- [x] `report.md`: add the field `no_external_review`. Tell the chat to name these runs in part 3. An older CLI has no such field.
- [x] `plugin/README.md`: correct the "Usage limit" row and add a "What Is New" section.
- [x] Set the plugin to the next free version (2.22.0 now): both manifests, each `metadata.version` and the table of `README.md`. Do not change `VERSION`, because this story adds no command and no option.
- [x] `AGENTS.md`: add one rule. A new path that runs with no external review sets `no_review`.
- [x] Remove the backlog item with `git rm` and remove its index line. In the chat relay item, replace the link to it with plain text.
- [x] Run `python3 scripts/run_tests.py`, `python3 -m unittest tests.test_plugin_contract` and `python3 scripts/validate_plugins.py`. They must pass before task 5. (All tests pass. The unit run exits 1 only for the known process limit: see `docs/backlog/20261229-unit-run-process-limit-flow-tests.md`.)

### Task 5: Verify acceptance criteria

- [x] Confirm that a test passes for each case: a short limit with the rule, a long limit with no rule, a Claude limit in the review phase and a later run after the reset.
- [x] Confirm that the tests with no wait line pass, with the rule and with a long limit and no rule.
- [x] Confirm that `AP report` gives the runs with no external review, with a test.
- [x] Run the full suite: `python3 scripts/run_tests.py --all`. (All 147 files pass. The machine was busy, so the first run stopped at a 1-hour limit after 60 files, and a second run did the other 87. `test_autopilot_epic_scenario` reached its 900 s limit in that run and passed alone: see `docs/backlog/20261213-autopilot-epic-scenario-repeated-prompt.md`.)

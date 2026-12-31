# Keep notification secrets out of run log lines

## Overview

**Goal.** No run log line that the driver shows holds a notification secret.

**Today.**
- ralphex sends its notifications itself. A failed send prints a warning with the request URL.
- That URL can be a webhook URL, or a Telegram URL with the bot token.
- The supervisor writes the line to `output.log`, to events and to the failure reason.

**After the change.**
- The supervisor replaces each secret with `[hidden]` when it reads the runner output.
- `output.log`, events, failure reasons, reports and diagnosis text get only the clean text.

```
runner stdout+stderr
        │
        ▼
   reader() ──▶ LogFilter ◀── notify_* secrets of the runner configs
                    │
      ┌─────────────┼─────────────┐
      ▼             ▼             ▼
  output.log     buffer      line scanners
      │             │             │
  wait activity  failure      events, errors,
  and diagnosis  reason       report
```
**Note:** all runner text has one entry point. The filter is there, so each later reader gets clean text.

**Non-goals.**
- Secrets of other keys, such as an agrouter `api_key`.
- Lines that the driver saved before this change.
- The progress file of ralphex, and the way that ralphex sends notifications.
- A new CLI version. Story 1 of the epic sets 1.5.0.

**Risks.**

| Risk | Effect |
|---|---|
| A secret is shorter than 6 characters | It stays. A short value would also hide normal words. The driver uses the same limit today |
| A service writes the secret in an unknown form | It can pass |
| A secret is a plain word in a webhook path or query value | It can pass alone. The full URL stays hidden. A word such as `ralphex` must not change each line |
| A password with spaces is in wrapped agent text | It can split over two lines and pass |
| A run started before the upgrade | Its supervisor keeps the old code |
| A secret is already in an old log | It stays there. The owner changes that secret |
| Story 1 also raises the plugin version | A merge conflict in the version lines can occur |

## Context

- Files involved:
  - `cli/autopilot_driver/notify.py` (`secrets_of`, `forms`, `values`)
  - `cli/autopilot_driver/decidejob.py` (`path_words`, `MIN_SECRET`)
  - `cli/autopilot_driver/supervisor/core.py` (`__init__`, `spawn`)
  - `cli/autopilot_driver/supervisor/scan.py` (`reader`)
  - `cli/autopilot_driver/gate.py` (`config_paths`, it reads `--config-dir`)
  - `tests/test_autopilot_notify.py` (unit), `tests/test_autopilot.py` (integration)
- Related patterns:
  - `decidejob.known_secrets` already drops plain path words such as `services`.
  - ralphex writes a notification warning to stderr as one line, with no wrap.
  - ralphex wraps agent text only at spaces, so a URL or a token stays whole.
- Dependencies: none. Standard library only.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task before the next one.
- Rule for every task: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- A shell command that runs the driver uses the isolation variables of "Autopilot Test Isolation" in `AGENTS.md`.
- Fix a small issue inside this scope now. Record each other real issue as one file in `docs/backlog/`.

## Validation Commands

- `python3 scripts/run_tests.py`

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Add the filter for runner output

**Files:**
- Modify: `cli/autopilot_driver/notify.py`
- Modify: `cli/autopilot_driver/decidejob.py`
- Modify: `tests/test_autopilot_notify.py`

Rule: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] Move `path_words`, `PATH_WORD` and `MIN_SECRET` to `notify.py`. `decidejob.py` uses them from there.
- [x] Add one shared helper in `notify.py`. It gives the `secrets_of` values of a settings dict, with no plain word of a webhook path or query value and no value shorter than `MIN_SECRET`.
- [x] Let `decidejob.known_secrets` use the helper. Its `--api-key` part stays in `decidejob.py`, with the same length limit.
- [x] Add `notify.log_secrets(paths)`. It gives the helper only the `notify_*` keys of each file. It skips a file that it cannot read (`OSError`, `ValueError`).
- [x] Add the class `notify.LogFilter(secrets)`. It replaces each form of `forms()`, also with `/` written as `\/`, with `[hidden]`. It ignores the letter case.
- [x] Add `LogFilter.feed(text, final=False)`. It holds back only the end of the text that can be the start of a secret. It never cuts inside a secret. With `final=True`, it gives all the text.
- [x] Write unit tests: split a line with a webhook URL and a Telegram token at each position. No output holds a secret or a secret part.
- [x] Write unit tests: URL-quoted and `\/` forms, a path word stays, a prompt such as `Enter number (1-4): ` passes at once, both config files count, no config changes nothing.
- [x] Run `python3 scripts/run_tests.py`. It must pass before task 2.

### Task 2: Use the filter in the supervisor

**Files:**
- Modify: `cli/autopilot_driver/supervisor/core.py`
- Modify: `cli/autopilot_driver/supervisor/scan.py`
- Modify: `tests/test_autopilot.py`

Rule: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] In `spawn`, read the secrets from `gate.config_paths(repo, cli_args)` and from `.ralphex/config` of the launch folder.
- [x] Keep the secrets of earlier attempts. A config change during a run then shows no old secret.
- [x] Give each reader thread its own `LogFilter`.
- [x] In `reader`, filter the decoded text before `take_output` and `read_line`. Flush the held text at the end of the output.
- [x] Add a fake runner mode to `tests/test_autopilot.py`. It prints the ralphex warning lines with a webhook URL and a Telegram token, also URL-quoted, then fails with an `error:` line.
- [x] Put one URL in the global config and one in the repository config of the test.
- [x] Test the failed run: no secret is in the `wait` output, in `report --session`, or in a file of the session folder. The failure reason shows `[hidden]`.
- [x] Add a short test: a secret that is only in the config of the `--config-dir` folder is hidden.
- [x] Add a short test: a secret that is only in `.ralphex/config` of the launch folder is hidden.
- [x] Add a short test: after a config change, a later attempt still hides the secret of an earlier attempt.
- [x] Run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_autopilot`. Both must pass before task 3.

### Task 3: Documents, backlog and plugin version

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`, `AGENTS.md`, `README.md`, `plugin/README.md`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, `plugin/skills/*/SKILL.md`
- Modify: `docs/backlog/README.md`, `docs/backlog/20261214-autopilot-telegram-notifier.md`
- Delete: `docs/backlog/20261207-autopilot-runner-log-notification-secrets.md`
- Create: `docs/backlog/20261231-autopilot-known-secrets-miss-config-dir.md`

Rule: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] In `driver.md`, describe the filter near "Runner Lines". Correct the sentence that says `output.log` holds the full CLI output.
- [x] In `AGENTS.md`, add the rule: runner text reaches the log, the buffer and the scanners only through `notify.LogFilter`.
- [x] Remove the backlog item of the notification secrets with `git rm`, and remove its index line.
- [x] Remove the link to that item from the Telegram notifier item.
- [x] Add one backlog item with its index line: `decidejob.known_secrets` does not read the folder of `--config-dir`.
- [x] Raise the plugin version from 2.27.0 to 2.27.1 in both manifests, in each `SKILL.md` and in `README.md`.
- [x] In `plugin/README.md`, set 2.27.1 in the "Status" line and add the section "What Is New in 2.27.1".
- [x] Run `python3 scripts/validate_plugins.py` and `python3 scripts/run_tests.py`. Both must pass before task 4.

### Task 4: Verify acceptance criteria

Rule: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [ ] Check each scope point of Story 1a against the diff: events, failure reasons, reports, diagnosis text, URL-quoted forms and the backlog item.
- [ ] Run `python3 scripts/run_tests.py --all`. Fix each failure and run only its file again.

## Post-Completion

- A real failed send with a real service is not part of the tests.
- If a secret is in an old log or an old chat, change that secret.

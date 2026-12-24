# Backlog navigation

Deferred work, one file per item: `docs/backlog/<YYYYMMDD>-<slug>.md`. The linked records hold the requirements and priority decisions. A fixed item is removed with `git rm` in the commit that fixes it.

## Actionable (`worth: yes`)

1. [Retry and continue until the final pull request is ready](20261211-autopilot-requeue-after-the-conductor-ended.md) (P1).
   Resolve conflicts, retry missing CI runners, and recover unfinished flows.

2. [Use a partner as a flow expert](20261201-autopilot-partner-flow-expert.md) (P2).
   Feature step 2 needs background partner mode. Keep the optional dependency and response-time limit.
3. [Use TypeSafe Jev for flow decisions](20261201-autopilot-jev-flow-decisions.md) (P2).
   Feature step 4: start with the triage recommendation. A classifier failure must not block the flow.
4. [Share limits, quota checks and a run cap per account across projects](20261206-autopilot-multi-project-account-limits.md) (P2).
5. [Do not skip a ticked task whose commit is missing after a runner crash](20261206-autopilot-restart-skips-uncommitted-task.md) (P2).
6. [Merge the story commits that came after the publish with a manual `design merge`](20261209-autopilot-design-merge-after-publish-commits.md) (P2).
   A fix after `published_sha` can stay outside the epic. The conductor checks it already (`conductpush.behind`). Keep the required publication check separate from the CI check below.
7. [Check the CI result before a manual `design merge`](20261206-autopilot-design-merge-checks-ci.md) (P2).
   The conductor merges a story only after the checks of its commit (Story 14). The manual command does not.
8. [Keep a separate runner account on a manual `AP resume`](20261207-autopilot-resume-moves-separate-runner.md) (P2).
   With no account switch, the session can move to the account of the command.
9. [Keep notification secrets of a run log out of the chat](20261207-autopilot-runner-log-notification-secrets.md) (P2).
   A send error can contain a webhook URL. Keep this requirement separate from the repository classifier guard.
10. [Count an answer in the session inbox as not final in the prompt check of a decision](20261210-autopilot-decision-check-inbox-answer.md) (P2).
   A correct answer of a decision model can settle `gave-up` before the supervisor reads its inbox.
11. [Resume a run of the conductor at the reset of a long usage limit](20261210-autopilot-conductor-resume-limit-at-reset.md) (P2).
    With no chat, a story run that fails on a long limit gets only a `run-failed` question, not a resume at the reset.
12. [Show the flow live in the orchestrator chat, for each host](20261210-autopilot-live-flow-view-in-chat.md) (P2).
    One snapshot feeds a Claude Code mod, a live Orca board, a Codex status line and `AP flow top`, with no model tokens.
13. [Show the flow in a live terminal view (AP flow top)](20261210-autopilot-flow-top-terminal-view.md) (P2).
14. [End an agent process that hangs after its session ended](20261213-autopilot-agent-hangs-after-its-session.md) (P2).
    The runner waits for a `claude -p` that does not exit. With no chat, the flow then waits with no end.
15. [Add a Telegram notifier](20261214-autopilot-telegram-notifier.md) (P2).
    A driver process like the watchdog sends questions, results and problems through a Telegram bot, as ralphex does, and answers a read-only `/status` command.
16. [Validate effective settings before a run](20261215-autopilot-validate-settings-before-run.md) (P2).
    Check the settings the run will use and suggest a fix for each invalid setting.
17. [Apply recommendations to routine questions throughout a flow](20261215-autopilot-answer-routine-questions.md) (P2).
    Apply safe recommendations immediately, including in preflight and during implementation.
18. [Send a desktop notification on Windows](20261206-autopilot-windows-desktop-notification.md) (P3).
19. [Wait for an orphan pull request create in `design publish`](20261206-autopilot-design-publish-orphan-create.md) (P3).
20. [Let `design merge` take a stopped story that has a ready pull request](20261206-autopilot-design-merge-stopped-story.md) (P3).
    `publish` records `published_status` as `stopped`, but `check_run` needs `done`. This is not the later-commit requirement above.
21. [Add a prompt-free `agrouter quota` command](20261206-agrouter-prompt-free-quota-command.md) (P3).
    The new command needs the separate agrouter usage-reply fix. Then add the caller step in autopilot.
22. [Do not read `CLAUDE_CONFIG_DIR=~/.claude` as the default Claude folder](20261207-autopilot-claude-config-dir-default.md) (P3).
23. [Let `AP stop` stop a session whose supervisor has not registered yet](20261207-autopilot-stop-during-start.md) (P3).
24. [Keep the owner chat when a process with no chat id resumes a session](20261207-autopilot-resume-loses-owner.md) (P3).
25. [Do not start a program of the repository folder on Windows](20261207-autopilot-windows-current-folder-lookup.md) (P3).
26. [Take the URL of a new pull request only from its own line](20261209-autopilot-request-url-of-a-notice.md) (P3).
27. [Show a notification when the iTerm session of the chat is gone](20261209-autopilot-iterm-missing-session.md) (P3).
28. [Do not read an unwrapped agent line that starts with `ERROR:` as a runner failure](20261209-autopilot-agent-error-line-false-update.md) (P3).
    Unittest output gives a false `⚠` update. A marker on runner lines in ralphex could fix it.
29. [Keep an answer that comes before the driver checks the outcome `asked`](20261211-autopilot-answer-before-asked-check.md) (P3).
    A fast answer to the question of a decision model settles `gave-up`, and the answer is lost.
30. [Give the recommend test time before its auto answer](20261210-autopilot-recommend-test-deadline-race.md) (P3).
    Its 2 s question deadline passes before the `recommend` process starts, also when the test runs alone.
31. [Let `design start` start an epic with no `gh` or `glab` when the driver runs it](20261210-autopilot-design-start-needs-gh.md) (P3).
    A story then has no request and no readable checks, so it also needs another proof for its merge.
32. [Check the worktree of a requeued story for an open merge](20261210-autopilot-requeue-open-merge.md) (P3).
    A stopped fix model can leave a merge open, and the new plan starts on top of it.
33. [Let the conductor continue a flow that `flow rebuild` made from the branches](20261211-autopilot-rebuild-has-no-conductor.md) (P3).
    A rebuild with no mirror writes no conductor record, so `flow recover` gives worker items again.
34. [Let the conductor continue a flow that autopilot 2.1.0 started](20261212-autopilot-adopt-a-flow-from-2-1-0.md) (P3).
    A flow from before the upgrade has no conductor record, so the chat runs its stories by hand.
35. [Let a flow start from an existing epic file, such as a converted svtlv design](20261211-autopilot-converted-epic-has-no-flow.md) (P3).
    The conductor starts an epic only from a task, so `autopilot-design --convert` ends with a ready file and no flow.
36. [Check the headers of a real design session against a real ralphex log](20261209-autopilot-design-session-headers.md) (P3).
    The model line of a design session assumes `plan iteration N` and `plan review round N`.
37. [Do not report a stall while the agent waits for a long command](20261213-autopilot-false-stall-in-a-long-command.md) (P3).
    A test suite of more than 20 min gives a false `No output` line.
38. [Keep the NoChat epic scenario alive after a restart of its fake runner](20261213-autopilot-epic-scenario-repeated-prompt.md) (P3).
    The fake asks its prompt again after a restart, and the test answers only once.
39. [Keep the expandable entries of the user PATH in the Windows install script](20261216-install-windows-path-entry-type.md) (P3).
- [Read `git log` output with no signature lines](20261224-autopilot-git-log-readers-and-show-signature.md) (P3).
  With `log.showSignature`, older readers do not find a signed commit, and `flow rebuild` can fail.
- [Restart the conductor when a blocked story is queued again](20261217-autopilot-conductor-ends-with-queued-stories.md) (P2).
- [Act on the answer of a fix question that used the last attempt](20261217-autopilot-fix-answer-after-last-attempt.md) (P2).
- [Accept a skipped required check on GitHub when only a review is missing](20261224-autopilot-skipped-check-and-a-missing-review.md) (P2).
  GitHub says `BLOCKED` for a missing review too, so the driver reads the skip as refused. The owner must change the rule.
- [Retry the push of the base merge after a temporary server error](20261224-autopilot-base-merge-push-gets-no-retry.md) (P2).
  One HTTP 503 on this push asks a question with no timer.

## Later (`worth: later`)

40. [Log a missing session after a second resume on the new account](20261208-autopilot-gone-session-after-second-resume.md) (P3).
41. [Carry the newer conversation after a switch back to an earlier account](20261208-autopilot-carry-older-copy-after-switch-back.md) (P3).
42. [Tell apart accounts that log in with a token or an API key](20261206-autopilot-account-record-token-logins.md) (P3).
43. [Stop the runner gracefully when SIGINT is ignored by the parent shell](20261206-autopilot-stop-with-ignored-sigint.md) (P3).
44. [Detect a new Codex login in the same `CODEX_HOME`](20261207-autopilot-codex-login-same-home.md) (P3).
    First decide if autopilot may read the account id from `auth.json`.
45. [Settle an account switch after a resume of its half-started session](20261207-autopilot-switch-failed-not-settled.md) (P3).
46. [Limit the restarts of a lost session by a worker](20261207-autopilot-worker-restart-has-no-budget.md) (P3).
47. [Simplify the agent rule and the setup lines of doctor](20261208-autopilot-simplify-setup-checks.md) (P3).
48. [Give a run with no flow the Orca chat target](20261208-autopilot-standalone-run-no-orca-chat.md) (P3).
49. [Wake the chat for a question that it never showed](20261209-autopilot-question-never-shown-no-wake-up.md) (P3).
50. [Wake the chat for a done flow with no final report](20261209-autopilot-done-flow-report-no-wake-up.md) (P3).
51. [Send the idle wake line when the network check is wrong](20261209-autopilot-idle-wake-wrong-network-check.md) (P3).
52. [Arm a wake-up for a limit that gives its reset only as text](20261208-autopilot-text-reset-gets-no-wake-up.md) (P3).
53. [Cancel the login question when the watchdog gives up on a paused run](20261208-autopilot-login-question-after-watchdog-gives-up.md) (P3).
54. [Let the watchdog compare the selected Orca profile](20261208-autopilot-watchdog-ignores-orca-profile.md) (P3).
55. [Wake a chat that hits a limit while no runner is limited](20261208-autopilot-chat-only-limit-no-wake-up.md) (P3).
56. [Report a config change between two attempts of one supervisor](20261208-autopilot-restart-config-change-not-reported.md) (P3).
57. [Keep the wake-up of a limited runner on a separate account](20261208-autopilot-wake-up-separate-runner-account.md) (P3).
58. [Do not read a heading such as `## Tasks` as a task in the wrong format](20261209-autopilot-plan-check-plural-headings.md) (P3).
59. [Name the test files that read a changed file](20261209-run-tests-files-that-read-a-changed-file.md) (P3).
    A test of a file text fails one or more tasks late, because a task runs only the tests of its modules.
60. [Publish a failed or stopped SIMPLE run as a draft from the driver](20261211-autopilot-simple-draft-of-failed-run.md) (P3).
    The conductor publishes a done run only, so the user must run `AP publish` for the commits of such a run.
61. [Hand the plan over safely when a run by hand starts during a revision](20261211-autopilot-run-by-hand-during-a-revision.md) (P2).
    The runner can read a plan with half of a revision, because the model stops only after the run starts.
62. [Rewrite the Autopilot CLI in Go](20261216-autopilot-rewrite-in-go.md) (P3).
63. [Stop the tests from reading `.autopilot/config` of the checkout](20261216-autopilot-tests-read-the-repository-config.md) (P3).
    A value that someone commits there changes the result of many tests.
64. [Make `set-docs` and `doc_drift` skip hidden Markdown files like the wrapper](20261216-set-docs-counts-hidden-markdown-files.md) (P3).
    The Bash wrapper skips `.notes.md`; the driver counts it. The Windows wrapper counts it too.
65. [Repair a pending decision whose job names a CLI version that is gone](20261216-decision-job-names-the-old-cli-after-an-upgrade.md) (P3).
    Homebrew removes the folder of the old version, and the job holds the full path of the driver.
66. [Stop the hook test from failing on a busy machine](20261217-hook-test-fails-under-load.md) (P3).
    The finder gives `--version` 4 seconds; under a high load (about 31) the hook prints nothing and the test fails with a JSON error.
67. [Stop a SIMPLE run from changing its own limits](20261223-autopilot-simple-run-edits-the-limits.md) (P3).
    Its agent can edit `.autopilot/config` of the flow checkout, and the new limits apply at once.
68. [Make the restart limit of a lost session chain a setting](20261223-autopilot-chain-restart-limit-is-not-a-setting.md) (P3).
    `watchdog.MAX_RESTARTS` stays a constant. The other restart limits are in `[limits]`.
69. [Start no retry of a decision whose prompt is closed](20261223-autopilot-closed-prompt-decision-retry.md) (P3).
    A retry that waits can start a model after the user answered the prompt.
70. [Run an epic on a Git host that `gh` and `glab` do not support](20261223-autopilot-epic-on-a-host-with-no-gh-or-glab.md) (P3).
    No tool can open a request or read its checks there, so `design start` refuses the repository.
71. [Stop the test of a hanging test file from failing on a busy machine](20261224-hang-test-fails-under-load.md) (P3).
    Its child must start Python and print a line in 3 seconds; under a high load (about 105) the log stays empty.
72. [Find why the upgrade test of a lost conductor fails sometimes on a busy machine](20261224-upgrade-test-fails-under-load.md) (P3).
    The resumed plan session ends with no plan in some runs, and a longer time limit does not help.
73. [Start the lost jobs of one GitHub run together](20261224-autopilot-lost-jobs-of-one-run-start-one-by-one.md) (P3).
    One rerun opens the run again, so the next lost job waits and `ci_wait` can end first.
74. [Merge the base into the epic branch one time when `retries` is 0](20261224-autopilot-zero-retries-keeps-the-base-out.md) (P3).
    The epic gate then never merges the base, so the final request can stay behind it.

75. [Start no fix model after a push of the user to the epic branch](20261224-autopilot-user-push-to-the-epic-before-try-again.md) (P3).
    A fix that the user pushes by hand is not seen, so `Try the decision again` starts a model.

76. [Finish a stopped publish before the epic gate waits for a clean worktree](20261224-autopilot-stopped-publish-leaves-files-that-hold-the-gate.md) (P3).
    A kill in the publish leaves its own files, and the user must commit them.

77. [Finish a flow whose request the owner merged while its publish was still open](20261224-autopilot-request-merged-while-a-publish-is-open.md) (P3).
    The gate merges the base first, so the merged request looks as if it misses a commit.

## Not worth doing now (`worth: no`)

## Existing plans

[Autopilot 2.0.0](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/plans/completed/20261201-autopilot-2-orchestrator.md) reached the default branch in [PR #2](https://github.com/svtlv/cc-stuff/pull/2). Its post-completion checks require real SIMPLE and COMPLEX flows, Codex with and without subagents, host plugin validation, and cross-platform CI evidence. The checked implementation tasks do not prove those manual checks.

[Autopilot 2.1.0](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/designs/completed/20261206-autopilot-limit-recovery.md) reached the default branch in [PR #24](https://github.com/svtlv/cc-stuff/pull/24). Its earlier supervisor, account-switch, and reset-wake work must not return as new deliverables. The linked residual records remain open.

[Autopilot 2.2.0](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/designs/completed/20261209-autopilot-ralphex-design-step.md) is implemented in [PR #41](https://github.com/svtlv/cc-stuff/pull/41). Its residual records are in the lists above.

Persistent ralphex session resume belongs to the ralphex repository. Its worktree restart and progress-preservation gaps remain separate outcomes.

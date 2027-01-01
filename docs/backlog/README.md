# Backlog navigation

Deferred work, one file per item: `docs/backlog/<YYYYMMDD>-<slug>.md`. The linked records hold the requirements and priority decisions. A fixed item is removed with `git rm` in the commit that fixes it.

## Actionable (`worth: yes`)

1. [Use a partner as a flow expert](20261201-autopilot-partner-flow-expert.md) (P2).
   Feature step 2 needs background partner mode. Keep the optional dependency and response-time limit.
2. [Use TypeSafe Jev for flow decisions](20261201-autopilot-jev-flow-decisions.md) (P2).
   Feature step 4: start with the triage recommendation. A classifier failure must not block the flow.
3. [Share limits, quota checks and a run cap per account across projects](20261206-autopilot-multi-project-account-limits.md) (P2).
4. [Do not skip a ticked task whose commit is missing after a runner crash](20261206-autopilot-restart-skips-uncommitted-task.md) (P2).
6. [Check the CI result before a manual `design merge`](20261206-autopilot-design-merge-checks-ci.md) (P2).
   The conductor merges a story only after the checks of its commit (Story 14). The manual command does not.
7. [Keep a separate runner account on a manual `AP resume`](20261207-autopilot-resume-moves-separate-runner.md) (P2).
   With no account switch, the session can move to the account of the command.
9. [Count an answer in the session inbox as not final in the prompt check of a decision](20261210-autopilot-decision-check-inbox-answer.md) (P2).
   A correct answer of a decision model can settle `gave-up` before the supervisor reads its inbox.
10. [Show the flow live in the orchestrator chat, for each host](20261210-autopilot-live-flow-view-in-chat.md) (P2).
    One snapshot feeds a Claude Code mod, a live Orca board, a Codex status line and `AP flow top`, with no model tokens.
11. [Show the flow in a live terminal view (AP flow top)](20261210-autopilot-flow-top-terminal-view.md) (P2).
12. [Add a Telegram notifier](20261214-autopilot-telegram-notifier.md) (P2).
    A driver process like the watchdog sends questions, results and problems through a Telegram bot, as ralphex does, and answers a read-only `/status` command.
13. [Validate effective settings before a run](20261215-autopilot-validate-settings-before-run.md) (P2).
    Check the settings the run will use and suggest a fix for each invalid setting.
14. [Apply recommendations to routine questions throughout a flow](20261215-autopilot-answer-routine-questions.md) (P2).
    Apply safe recommendations immediately, including in preflight and during implementation.
15. [Send a desktop notification on Windows](20261206-autopilot-windows-desktop-notification.md) (P3).
16. [Add the caller step for prompt-free agrouter quota data](20261206-agrouter-prompt-free-quota-command.md) (P3).
    The Max usage-reply fix is merged. The separate agrouter quota interface and this caller step remain open.
17. [Do not read `CLAUDE_CONFIG_DIR=~/.claude` as the default Claude folder](20261207-autopilot-claude-config-dir-default.md) (P3).
18. [Let `AP stop` stop a session whose supervisor has not registered yet](20261207-autopilot-stop-during-start.md) (P3).
19. [Keep the owner chat when a process with no chat id resumes a session](20261207-autopilot-resume-loses-owner.md) (P3).
20. [Do not start a program of the repository folder on Windows](20261207-autopilot-windows-current-folder-lookup.md) (P3).
21. [Take the URL of a new pull request only from its own line](20261209-autopilot-request-url-of-a-notice.md) (P3).
22. [Show a notification when the iTerm session of the chat is gone](20261209-autopilot-iterm-missing-session.md) (P3).
23. [Do not read an unwrapped agent line that starts with `ERROR:` as a runner failure](20261209-autopilot-agent-error-line-false-update.md) (P3).
    Unittest output gives a false `⚠` update. A marker on runner lines in ralphex could fix it.
24. [Keep an answer that comes before the driver checks the outcome `asked`](20261211-autopilot-answer-before-asked-check.md) (P3).
    A fast answer to the question of a decision model settles `gave-up`, and the answer is lost.
25. [Give the recommend test time before its auto answer](20261210-autopilot-recommend-test-deadline-race.md) (P3).
    Its 2 s question deadline passes before the `recommend` process starts, also when the test runs alone.
26. [Let `design start` start an epic with no `gh` or `glab` when the driver runs it](20261210-autopilot-design-start-needs-gh.md) (P3).
    A story then has no request and no readable checks, so it also needs another proof for its merge.
27. [Let the conductor continue a flow that autopilot 2.1.0 started](20261212-autopilot-adopt-a-flow-from-2-1-0.md) (P3).
    A flow from before the upgrade has no conductor record, so the chat runs its stories by hand.
28. [Let a flow start from an existing epic file, such as a converted svtlv design](20261211-autopilot-converted-epic-has-no-flow.md) (P3).
    The conductor starts an epic only from a task, so `autopilot-design --convert` ends with a ready file and no flow.
29. [Check the headers of a real design session against a real ralphex log](20261209-autopilot-design-session-headers.md) (P3).
    The model line of a design session assumes `plan iteration N` and `plan review round N`.
30. [Do not report a stall while the agent waits for a long command](20261213-autopilot-false-stall-in-a-long-command.md) (P3).
    A test suite of more than 20 min gives a false `No output` line.
31. [Keep the NoChat epic scenario alive after a restart of its fake runner](20261213-autopilot-epic-scenario-repeated-prompt.md) (P3).
    The fake asks its prompt again after a restart, and the test answers only once.
32. [Keep the expandable entries of the user PATH in the Windows install script](20261216-install-windows-path-entry-type.md) (P3).
- [Accept a skipped required check on GitHub when only a review is missing](20261224-autopilot-skipped-check-and-a-missing-review.md) (P2).
  GitHub says `BLOCKED` for a missing review too, so the driver reads the skip as refused. The owner must change the rule.
- [Keep the names of local files out of the "Draft because" section](20261225-autopilot-draft-reasons-name-local-files.md) (P3).
  A publish of a stopped run writes the names of files that are not committed into the request body.
- [Stop the publish of a SIMPLE run from writing in a paused flow](20261227-autopilot-simple-publish-writes-in-a-paused-flow.md) (P3).
  A conductor that read the flow as `active` can push after the flow became `paused`.
- [Keep the timers of the other questions when the first one has no end](20261227-autopilot-question-with-no-end-holds-the-queue.md) (P2).
  An unanswered `run-stopped` question holds the response times of the questions behind it.
- [Record a change request that comes while a flow is paused](20261227-autopilot-change-add-in-a-paused-flow.md) (P2).
  `change add` refuses it for good, and the owner must add it again after `flow resume`.
- [Let `design merge` end a story that was merged on the host before a newer run](20261227-autopilot-design-merge-after-a-host-merge-and-a-newer-run.md) (P3).
  `design merge` asks for a publish, and the publish records nothing.
- [Count the worktree of a side task follow-up for the overlap check](20270101-autopilot-side-follow-up-overlap.md) (P3).
  A follow-up uses `--dir`, so its changes give no overlap message.
- [Compare the whitespace of a cherry-picked commit in the merge proof](20261228-autopilot-patch-proof-ignores-whitespace.md) (P3).
  `git cherry` reads two commits that differ only in whitespace as equal, so the clean-up can remove such a side branch.
- [Read the run branch of a SIMPLE flow that runs in the checkout as a target of side work](20261228-autopilot-side-target-misses-a-run-in-the-checkout.md) (P3).
  Side work that is merged only into this branch stays, and the report calls it not merged.
- [Give a correct step for side work that is merged into a run branch that the driver never pushed](20261228-autopilot-side-work-in-an-unpushed-run-branch.md) (P3).
  With the publish choice `off`, the side work stays, and the report asks for a merge that is done.
- [Stop the flow for a rejected design draft when the conductor is lost](20261228-autopilot-draft-rejection-after-a-lost-conductor.md) (P3).
  The end pass skips the questions of a session prompt, so the flow ends `incomplete` and not `stopped`.
- [Count the ticks of a plan that a later commit removed in `flow rebuild`](20261228-autopilot-rebuild-misses-a-committed-plan-removal.md) (P3).
  A committed removal of a ticked plan makes the story `planning`, so finished work can run again.
- [Stop `flow rebuild` when a Git check of a story branch gives no answer](20261228-autopilot-rebuild-reads-a-git-timeout-as-no-branch.md) (P3).
  A Git command that runs past its time limit reads as "no branch", so a story with work stays `queued`.
- [Apply a shorter usage_wait to a live sleep for each limit](20261229-autopilot-shorter-usage-wait-and-a-live-limit-sleep.md) (P3).
  A live supervisor sleeps until the reset, but a lost one fails at once.
- [Remove the report row of a kept branch that the owner deleted by hand](20261229-autopilot-report-row-stays-after-a-manual-delete.md) (P3).
  The clean-up saves no removal by hand, so the report still asks the owner to remove the branch.
- [Remove an empty worktree folder that comes back after its removal](20261229-autopilot-folder-made-again-after-a-removal.md) (P3).
  The clean-up does not look again at finished work, so an empty folder that is made again stays.
- [Give all agents of autopilot on one computer a common message bus](20261229-autopilot-message-bus-for-all-agents.md) (P2).
  Parallel runs, subagents, stories, epics and flows do not see each other, so they can do one job twice or make conflicts.
- [Keep the create with no answer of a SIMPLE publish until the host shows it](20261230-autopilot-simple-publish-create-with-no-answer.md) (P2).
  Its journal ends with no request, and the host can open one later.
- [Check the launch of the report model with a real Claude Code](20261231-autopilot-report-model-real-claude-check.md) (P2).
  Only a fake `claude` ran with the flags, and the help text permits built-in MCP servers and plugins.
- [Run one real epic with a chat at a low reasoning effort](20261231-autopilot-relay-real-chat-check.md) (P2).
  Only a test acted as the chat. The owner does this check after the release of CLI 1.4.0.
- [Restore the state of a lost session also when the new supervisor starts slowly](20270101-autopilot-resume-loses-state-after-a-slow-start.md) (P2).
  After 5 seconds, `AP resume` of a session with no flow marks the old session as ended, so its queued stop is lost.
- [Take `--to=ADDRESS` as an address in `autopilot-bus say`](20270101-autopilot-bus-say-equals-form-of-to.md) (P3).
  With the text on standard input, the command posts the option itself to the whole channel.
- [Keep the files of another flow out of the live record of a SIMPLE story](20270101-autopilot-simple-story-lists-files-of-another-flow.md) (P3).
  In a shared checkout, `who` can show these files, and the story can get a wrong overlap message.

## Later (`worth: later`)

33. [Log a missing session after a second resume on the new account](20261208-autopilot-gone-session-after-second-resume.md) (P3).
34. [Carry the newer conversation after a switch back to an earlier account](20261208-autopilot-carry-older-copy-after-switch-back.md) (P3).
35. [Tell apart accounts that log in with a token or an API key](20261206-autopilot-account-record-token-logins.md) (P3).
36. [Stop the runner gracefully when SIGINT is ignored by the parent shell](20261206-autopilot-stop-with-ignored-sigint.md) (P3).
37. [Detect a new Codex login in the same `CODEX_HOME`](20261207-autopilot-codex-login-same-home.md) (P3).
    First decide if autopilot may read the account id from `auth.json`.
38. [Settle an account switch after a resume of its half-started session](20261207-autopilot-switch-failed-not-settled.md) (P3).
39. [Limit the restarts of a lost session by a worker](20261207-autopilot-worker-restart-has-no-budget.md) (P3).
40. [Simplify the agent rule and the setup lines of doctor](20261208-autopilot-simplify-setup-checks.md) (P3).
41. [Give a run with no flow the Orca chat target](20261208-autopilot-standalone-run-no-orca-chat.md) (P3).
42. [Wake the chat for a question that it never showed](20261209-autopilot-question-never-shown-no-wake-up.md) (P3).
44. [Send the idle wake line when the network check is wrong](20261209-autopilot-idle-wake-wrong-network-check.md) (P3).
45. [Arm a wake-up for a limit that gives its reset only as text](20261208-autopilot-text-reset-gets-no-wake-up.md) (P3).
46. [Cancel the login question when the watchdog gives up on a paused run](20261208-autopilot-login-question-after-watchdog-gives-up.md) (P3).
47. [Let the watchdog compare the selected Orca profile](20261208-autopilot-watchdog-ignores-orca-profile.md) (P3).
48. [Wake a chat that hits a limit while no runner is limited](20261208-autopilot-chat-only-limit-no-wake-up.md) (P3).
49. [Report a config change between two attempts of one supervisor](20261208-autopilot-restart-config-change-not-reported.md) (P3).
50. [Keep the wake-up of a limited runner on a separate account](20261208-autopilot-wake-up-separate-runner-account.md) (P3).
51. [Do not read a heading such as `## Tasks` as a task in the wrong format](20261209-autopilot-plan-check-plural-headings.md) (P3).
52. [Name the test files that read a changed file](20261209-run-tests-files-that-read-a-changed-file.md) (P3).
    A test of a file text fails one or more tasks late, because a task runs only the tests of its modules.
53. [Hand the plan over safely when a run by hand starts during a revision](20261211-autopilot-run-by-hand-during-a-revision.md) (P2).
    The runner can read a plan with half of a revision, because the model stops only after the run starts.
54. [Rewrite the Autopilot CLI in Go](20261216-autopilot-rewrite-in-go.md) (P3).
55. [Stop the tests from reading `.autopilot/config` of the checkout](20261216-autopilot-tests-read-the-repository-config.md) (P3).
    A value that someone commits there changes the result of many tests.
56. [Make `set-docs` and `doc_drift` skip hidden Markdown files like the wrapper](20261216-set-docs-counts-hidden-markdown-files.md) (P3).
    The Bash wrapper skips `.notes.md`; the driver counts it. The Windows wrapper counts it too.
57. [Repair a pending decision whose job names a CLI version that is gone](20261216-decision-job-names-the-old-cli-after-an-upgrade.md) (P3).
    Homebrew removes the folder of the old version, and the job holds the full path of the driver.
58. [Stop a SIMPLE run from changing its own limits](20261223-autopilot-simple-run-edits-the-limits.md) (P3).
    Its agent can edit `.autopilot/config` of the flow checkout, and the new limits apply at once.
59. [Make the restart limit of a lost session chain a setting](20261223-autopilot-chain-restart-limit-is-not-a-setting.md) (P3).
    `watchdog.MAX_RESTARTS` stays a constant. The other restart limits are in `[limits]`.
60. [Keep the supervisor alive when the state folder goes during a write](20261223-autopilot-supervisor-write-during-a-state-loss.md) (P3).
    The write raises, and the session ends as `failed` with no restore. A mirror test shows it on a busy machine.
61. [End the wait for a run session whose folder is gone](20261224-autopilot-run-session-folder-gone.md) (P3).
    The story stays in the stage `run` with no question. A plan session with no records gets one.
62. [Count the decision starts of a decision whose folder is gone](20261224-autopilot-budget-misses-a-lost-decision-folder.md) (P3).
    The budget of a story reads only the folders that exist, so the story can start more models than its limit.
63. [Cancel the question of an unreadable decision when its story ends](20261224-autopilot-ended-story-leaves-an-open-question.md) (P3).
    The question stays open until the flow ends, and its answer has no effect.
64. [Let a stop answer to a question of a change request stop the flow](20261224-autopilot-change-batch-ignores-a-stop-answer.md) (P3).
    The batch blocks one story or refuses the change, and the other stories go on.
66. [Stop the time limits of the tests from failing on a busy machine](20261224-test-time-limits-fail-under-load.md) (P3).
    A side line test permits 5 seconds, a test helper 60 and the finder 4. All three can be too short under load.
67. [Run an epic on a Git host that `gh` and `glab` do not support](20261223-autopilot-epic-on-a-host-with-no-gh-or-glab.md) (P3).
    No tool can open a request or read its checks there, so `design start` refuses the repository.
68. [Stop the test of a hanging test file from failing on a busy machine](20261224-hang-test-fails-under-load.md) (P3).
    Its child must start Python and print a line in 3 seconds; under a high load (about 105) the log stays empty.
69. [Find why the upgrade test of a lost conductor fails sometimes on a busy machine](20261224-upgrade-test-fails-under-load.md) (P3).
    The resumed plan session ends with no plan in some runs, and a longer time limit does not help.
70. [Start the lost jobs of one GitHub run together](20261224-autopilot-lost-jobs-of-one-run-start-one-by-one.md) (P3).
    One rerun opens the run again, so the next lost job waits and `ci_wait` can end first.
73. [End a wait of a session also when a new attempt has fewer sections](20261224-autopilot-wait-loss-section-count.md) (P3).
74. [Find a hung agent also when another chat writes in the same folder](20261224-autopilot-hang-check-shared-folder.md) (P3).
75. [Do not take a commit of the owner as the fix before a conductor saw the end of a model](20261224-autopilot-owner-commit-before-the-next-pass.md) (P3).
    A commit between the end of a model and the next pass of a conductor counts as the model's commit.

76. [Remove the list of problems when the owner publishes an epic by hand](20261224-autopilot-manual-epic-publish-keeps-the-list.md) (P3).
    `AP design publish` marks the draft ready, and its text still says `Do not merge yet`.
77. [Bring back a lost flow log before a command writes into it](20261230-autopilot-restore-line-hides-a-lost-flow-log.md) (P2).
    A new short log hides the long log of the mirror, so the driver can ignore a rule of the user.
79. [Send the report line to a chat that watches but is at its usage limit](20261230-autopilot-limited-chat-gets-no-report-line.md) (P3).
    Its `flow next` takes the line, and the chat cannot read it, so no wake line comes.
80. [Show a running conductor to the update question](20261230-autopilot-doctor-sessions-miss-a-waiting-conductor.md) (P3).
    A conductor that waits for CI has no session, so the question can recommend an upgrade.
81. [Keep a running flow alive through `brew upgrade`](20261230-autopilot-brew-upgrade-removes-the-folder-of-a-running-flow.md) (P2).
    Homebrew removes the old version folder, and the recommendation to continue does not stop the user.
82. [Read the folder of `--config-dir` for the known secrets of a decision](20261231-autopilot-known-secrets-miss-config-dir.md) (P3).
    `decidejob.known_secrets` reads the default global config only, so it can miss a secret of that folder.
83. [Make the secret pattern fast for a text with a very long word](20261231-autopilot-secret-pattern-slow-on-a-long-word.md) (P3).
    A word of 4,000 letters takes seconds in `ini.scrub` and in the filter of the message bus.

## Not worth doing now (`worth: no`)

## Existing plans

[Autopilot 2.0.0](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/plans/completed/20261201-autopilot-2-orchestrator.md) reached the default branch in [PR #2](https://github.com/svtlv/cc-stuff/pull/2). Its post-completion checks require real SIMPLE and COMPLEX flows, Codex with and without subagents, host plugin validation, and cross-platform CI evidence. The checked implementation tasks do not prove those manual checks.

[Autopilot 2.1.0](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/designs/completed/20261206-autopilot-limit-recovery.md) reached the default branch in [PR #24](https://github.com/svtlv/cc-stuff/pull/24). Its earlier supervisor, account-switch, and reset-wake work must not return as new deliverables. The linked residual records remain open.

[Autopilot 2.2.0](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/designs/completed/20261209-autopilot-ralphex-design-step.md) is implemented in [PR #41](https://github.com/svtlv/cc-stuff/pull/41). Its residual records are in the lists above.

Persistent ralphex session resume belongs to the ralphex repository. Its worktree restart and progress-preservation gaps remain separate outcomes.

# Backlog navigation

Deferred work, one file per item: `docs/backlog/<YYYYMMDD>-<slug>.md`. The linked records hold the requirements and priority decisions. A fixed item is removed with `git rm` in the commit that fixes it.

## Actionable (`worth: yes`)

1. [Use TypeSafe Jev to make decisions in the autopilot flow](20261201-autopilot-jev-flow-decisions.md) (P2).
2. [Use a partner agent as an expert for autopilot flow questions](20261201-autopilot-partner-flow-expert.md) (P2).
3. [Add a prompt-free `agrouter quota` command and `readiness` in the decision JSON](20261206-agrouter-prompt-free-quota-command.md) (P3).
4. [Check the CI result before a story merge](20261206-autopilot-design-merge-checks-ci.md) (P2).
5. [Let `design merge` take a stopped story that has a ready pull request](20261206-autopilot-design-merge-stopped-story.md) (P3).
6. [Wait for an orphan pull request create in `design publish`](20261206-autopilot-design-publish-orphan-create.md) (P3).
7. [Share limits, quota checks and a run cap per account across projects](20261206-autopilot-multi-project-account-limits.md) (P2).
8. [Do not skip a ticked task whose commit is missing after a runner crash](20261206-autopilot-restart-skips-uncommitted-task.md) (P2).
9. [Send a desktop notification on Windows](20261206-autopilot-windows-desktop-notification.md) (P3).
10. [Do not read `CLAUDE_CONFIG_DIR=~/.claude` as the default Claude folder](20261207-autopilot-claude-config-dir-default.md) (P3).
11. [Keep the owner chat when a process with no chat id resumes a session](20261207-autopilot-resume-loses-owner.md) (P3).
12. [Keep a separate runner account on a manual `AP resume`](20261207-autopilot-resume-moves-separate-runner.md) (P2).
13. [Keep notification secrets of a run log out of the chat](20261207-autopilot-runner-log-notification-secrets.md) (P2).
14. [Let `AP stop` stop a session whose supervisor has not registered yet](20261207-autopilot-stop-during-start.md) (P3).
15. [Do not start a program of the repository folder on Windows](20261207-autopilot-windows-current-folder-lookup.md) (P3).
16. [Do not read an unwrapped agent line that starts with `ERROR:` as a runner failure](20261209-autopilot-agent-error-line-false-update.md) (P3).
17. [Merge the story commits that came after the publish](20261209-autopilot-design-merge-after-publish-commits.md) (P2).
18. [Check the headers of a real design session against a real ralphex log](20261209-autopilot-design-session-headers.md) (P3).
19. [Show a notification when the iTerm session of the chat is gone](20261209-autopilot-iterm-missing-session.md) (P3).
20. [Take the URL of a new pull request only from its own line](20261209-autopilot-request-url-of-a-notice.md) (P3).
21. [Resume a run of the conductor at the reset of a long usage limit](20261210-autopilot-conductor-resume-limit-at-reset.md) (P2).
22. [Make the decision budget of a flow fit an epic with many stories](20261210-autopilot-decision-budget-per-story.md) (P2).
23. [Count an answer in the session inbox as not final in the prompt check of a decision](20261210-autopilot-decision-check-inbox-answer.md) (P2).
24. [Let design start start an epic with no gh or glab when the driver runs it](20261210-autopilot-design-start-needs-gh.md) (P3).
25. [Show the flow in a live terminal view (AP flow top)](20261210-autopilot-flow-top-terminal-view.md) (P2).
26. [Show the flow live in the orchestrator chat, for each host](20261210-autopilot-live-flow-view-in-chat.md) (P2).
27. [Give the recommend test time before its auto answer](20261210-autopilot-recommend-test-deadline-race.md) (P3).
28. [Check the worktree of a requeued story for an open merge](20261210-autopilot-requeue-open-merge.md) (P3).
29. [Keep an answer that comes before the driver checks the outcome `asked`](20261211-autopilot-answer-before-asked-check.md) (P3).
30. [Let a flow start from an existing epic file, such as a converted svtlv design](20261211-autopilot-converted-epic-has-no-flow.md) (P3).
31. [Let the conductor continue a flow that `flow rebuild` made from the branches](20261211-autopilot-rebuild-has-no-conductor.md) (P3).
32. [Start the conductor again for a story that the user queues after the conductor ended](20261211-autopilot-requeue-after-the-conductor-ended.md) (P3).
33. [Let the conductor continue a flow that autopilot 2.1.0 started](20261212-autopilot-adopt-a-flow-from-2-1-0.md) (P3).
34. [End an agent process that hangs after its session ended](20261213-autopilot-agent-hangs-after-its-session.md) (P2).
35. [Keep the NoChat epic scenario alive after a restart of its fake runner](20261213-autopilot-epic-scenario-repeated-prompt.md) (P3).
36. [Do not report a stall while the agent waits for a long command](20261213-autopilot-false-stall-in-a-long-command.md) (P3).
37. [Run the side work of the user in a routed subagent, so the chat only orchestrates](20261213-autopilot-side-work-subagents.md) (P2).
38. [Add a Telegram notifier, so a user away from the terminal learns of questions, results and problems](20261214-autopilot-telegram-notifier.md) (P2).
39. [Apply recommendations to routine questions throughout a flow](20261215-autopilot-answer-routine-questions.md) (P2).
40. [Validate effective settings before a run](20261215-autopilot-validate-settings-before-run.md) (P2).

## Later (`worth: later`)

41. [Tell apart accounts that log in with a token or an API key](20261206-autopilot-account-record-token-logins.md) (P3).
42. [Stop the runner gracefully when SIGINT is ignored by the parent shell](20261206-autopilot-stop-with-ignored-sigint.md) (P3).
43. [Detect a new Codex login in the same `CODEX_HOME`](20261207-autopilot-codex-login-same-home.md) (P3).
44. [Settle an account switch after a resume of its half-started session](20261207-autopilot-switch-failed-not-settled.md) (P3).
45. [Limit the restarts of a lost session by a worker](20261207-autopilot-worker-restart-has-no-budget.md) (P3).
46. [Carry the newer conversation after a switch back to an earlier account](20261208-autopilot-carry-older-copy-after-switch-back.md) (P3).
47. [Wake a chat that hits a limit while no runner is limited](20261208-autopilot-chat-only-limit-no-wake-up.md) (P3).
48. [Log a missing session after a second resume on the new account](20261208-autopilot-gone-session-after-second-resume.md) (P3).
49. [Cancel the login question when the watchdog gives up on a paused run](20261208-autopilot-login-question-after-watchdog-gives-up.md) (P3).
50. [Report a config change between two attempts of one supervisor](20261208-autopilot-restart-config-change-not-reported.md) (P3).
51. [Simplify the agent rule and the setup lines of doctor](20261208-autopilot-simplify-setup-checks.md) (P3).
52. [Give a run with no flow the Orca chat target](20261208-autopilot-standalone-run-no-orca-chat.md) (P3).
53. [Arm a wake-up for a limit that gives its reset only as text](20261208-autopilot-text-reset-gets-no-wake-up.md) (P3).
54. [Keep the wake-up of a limited runner on a separate account](20261208-autopilot-wake-up-separate-runner-account.md) (P3).
55. [Let the watchdog compare the selected Orca profile](20261208-autopilot-watchdog-ignores-orca-profile.md) (P3).
56. [Wake the chat for a done flow with no final report](20261209-autopilot-done-flow-report-no-wake-up.md) (P3).
57. [Send the idle wake line when the network check is wrong](20261209-autopilot-idle-wake-wrong-network-check.md) (P3).
58. [Do not read a heading such as `## Tasks` as a task in the wrong format](20261209-autopilot-plan-check-plural-headings.md) (P3).
59. [Wake the chat for a question that it never showed](20261209-autopilot-question-never-shown-no-wake-up.md) (P3).
60. [Name the test files that read a changed file](20261209-run-tests-files-that-read-a-changed-file.md) (P3).
61. [Hand the plan over safely when a run by hand starts during a revision](20261211-autopilot-run-by-hand-during-a-revision.md) (P2).
62. [Publish a failed or stopped SIMPLE run as a draft from the driver](20261211-autopilot-simple-draft-of-failed-run.md) (P3).
63. [Stop the tests from reading `.autopilot/config` of the checkout](20261216-autopilot-tests-read-the-repository-config.md) (P3).
64. [Rewrite the Autopilot CLI in Go](20261216-autopilot-rewrite-in-go.md) (P3).

## Not worth doing now (`worth: no`)

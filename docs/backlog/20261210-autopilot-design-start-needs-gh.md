---
worth: yes
added: 2026-12-10
where: cli/autopilot_driver/steps.py:103
finding_key: autopilot-design-start-needs-gh
priority: P3
---
# Let design start start an epic with no gh or glab when the driver runs it

## Evidence

Story 12 of the epic [`docs/designs/completed/20261209-autopilot-ralphex-design-step.md`](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/designs/completed/20261209-autopilot-ralphex-design-step.md) says: with no `gh` or `glab`, the story goes on with no CI wait. The conductor does this. `publish` records `pr_skipped` (`publish.NO_TOOL`), `epicmerge.no_request` accepts such a story when `driver_steps` is on, and the epic ends with the question `Finish with no pull request`.

But `designstart.start_epic` calls `steps.publish_access` first. It raises `gh is not installed: install it and log in (gh auth login), because every story goes through a pull request`. It also refuses a tool that is not logged in, and a host that is not GitHub or GitLab. So an epic never starts in such a repository. The conductor then asks the driver question `design-start` (`Stop the flow`, `Try again`).

So the path with no CI wait runs only when the tool goes away after the start of the epic. `Scenario.test_no_gh_merges_with_no_ci_wait` of `tests/test_autopilot_conductor_end_git.py` removes the fake `gh` after `design start` for this reason. The test found the gap in Task 7 of Story 12 (plan [`20261210-autopilot-story-12-publish-wait-for-ci-merge-and-finish-from-the-driver.md`](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/plans/completed/20261210-autopilot-story-12-publish-wait-for-ci-merge-and-finish-from-the-driver.md)).

Story 14 (plan [`20261211-autopilot-story-14-rewrite-the-orchestrator-and-the-docs-and-turn-the-driver-on.md`](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/plans/completed/20261211-autopilot-story-14-rewrite-the-orchestrator-and-the-docs-and-turn-the-driver-on.md)) turned `driver_steps` on by default. It kept the refusal of `design start` and changed no code: the epic needs the request tool at its start. "The End Stages" of `driver.md` says so: the path with no CI wait and with no pull request runs only when the tool goes away after the start of the epic. The layout test `test_an_epic_does_not_start_with_no_request_tool` checks this text. The item stays open for the user decision on an epic with no request tool.

**Update, 2026-12-24:** Story 3 of the epic `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md` removed the path with no CI wait. A tool that goes away after the start of the epic merges nothing now: the story becomes `blocked` with no proof for its merge (`conductend.no_proof`). The test is `Scenario.test_a_missing_gh_merges_nothing` of `tests/test_autopilot_conductor_end_git.py`. So an epic with no request tool also needs another proof for each merge.

## Acceptance criteria

- [ ] The user decided if an epic may start with no request tool, and what is the proof for its merges.
- [ ] If yes: with the driver on (the default), `design start` starts an epic in a repository with a remote and with no `gh` or `glab`, and the flow log says that no pull request comes and what replaces the checks.
- [ ] With the value `off` of `driver_steps` (the tests of the old worker code), `design start` refuses as today.
- [ ] `flow rebuild`, which calls `publish_access` too, follows the same rule.
- [ ] A test starts an epic with no `gh` and merges a story with the proof of the decision.

## Related work

- [20261223-autopilot-epic-on-a-host-with-no-gh-or-glab.md](20261223-autopilot-epic-on-a-host-with-no-gh-or-glab.md): an epic on a host that no tool supports
- Story 14 of [docs/designs/completed/20261209-autopilot-ralphex-design-step.md](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/designs/completed/20261209-autopilot-ralphex-design-step.md): it turned `driver_steps` on by default and kept the refusal
- [20261211-autopilot-remove-the-worker-path-code.md](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/backlog/20261211-autopilot-remove-the-worker-path-code.md): it removes the value `off` and the worker code

---
worth: later
added: 2026-12-23
where: cli/autopilot_driver/steps.py:102
finding_key: autopilot-epic-on-a-host-with-no-gh-or-glab
priority: P3
---
# Run an epic on a Git host that gh and glab do not support

## Evidence

An epic needs a pull request for each story and a proof that its checks permit the merge. The driver reads both with `gh` (GitHub) or `glab` (GitLab). For another host, such as Bitbucket or Gitea, `steps.publish_access` refuses `design start`: `no pull request support for <url>`. So an epic does not start there.

The CI wait has the same limit. `cihost.host_of` gives no host for such a URL, so each read is a failed read. The result is `unknown`, and the story becomes `blocked` (`conductend.no_proof`). Only a remote with no host, such as a local folder, needs no checks (`conductpush.no_host`).

Story 3 of the epic `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md` had the open question 7: what can a user of such a host do? The recommended option was: add no setting now. The timer took it, because the owner gave no reply.

One possible answer is a setting in the user config that names a host with no required checks. The repository config must not set it: a repository could then switch off its own proof.

The unknown that decides the value of a fix: whether a user of Autopilot has a repository on such a host.

## Acceptance criteria

- [ ] The owner decided how a story on such a host gets its proof: a setting in the user config, or support for one more host in `cihost`.
- [ ] `design start` starts an epic on a host that the decision permits, and it refuses each other one as today.
- [ ] A repository config cannot switch off the proof of a merge.
- [ ] The flow log and the report say that the driver read no checks for such a story.
- [ ] A test covers a permitted host, a host that is not permitted and a repository config that tries to permit one.

## Related work

- [20261210-autopilot-design-start-needs-gh.md](20261210-autopilot-design-start-needs-gh.md): an epic on GitHub or GitLab with no installed tool.

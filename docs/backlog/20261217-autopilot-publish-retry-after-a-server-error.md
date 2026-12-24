---
worth: yes
added: 2026-12-17
where: cli/autopilot_driver/conductend.py
finding_key: autopilot-publish-retry-after-a-server-error
priority: P2
---
# Try the publish of a story again after a server error of the host

## Evidence

Seen on 2026-12-17 in the flow `flow-20261217-134036-5593` (CLI 1.0.0). The run of story 2 was done and its branch was pushed. Then `gh pr create` failed one time with a server error of GitHub: `GraphQL: Something went wrong while executing your query`. The conductor tried no second time. It asked the driver question `publish`, whose recommendation is `Stop the flow`.

No reply came in 15 minutes, so the timer blocked the story. Stories 5 and 6 were blocked too, because they need story 2. A blocked story starts again only with a requeue (`design step N --state queued`), and a requeue starts a new plan session and a new run ("The Driver Questions" in `plugin/skills/autopilot/references/driver.md`). So one short fault of the host costs a full story, though only the pull request was missing.

Since the plugin 2.6.0, a requeue of a story with a done run goes on at its publish, with no new plan session and no new run (`conductstart.done_run`). The automatic try after a server error is still missing.

## Acceptance criteria

- [ ] A pull request create that fails with a server error of the host (a 5xx answer or the GraphQL text above) is tried again with a wait, a fixed number of times, before the driver question
- [ ] A second try first looks for an open request of the branch, so it makes no duplicate
- [x] A story that the timer blocked at the publish can continue at the publish, with no new plan session and no new run
- [ ] Tests with a fake gh cover a server error that ends, a server error that stays and an error that is not a server error

## Related work

- None recorded.

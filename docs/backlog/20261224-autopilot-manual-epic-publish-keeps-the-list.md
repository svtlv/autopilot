---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/steps.py:publish_epic
finding_key: manual-epic-publish-keeps-the-list
priority: P3
---
# Remove the list of problems when the owner publishes an epic by hand

## Evidence

The end of an epic with an open problem writes a marked part (`Do not merge yet`) into the final request (`finalpr`). When the owner merges the last story by hand and runs `AP design publish --flow <flow>`, the command marks the draft ready. It does not change the text, so the request is ready and still says `Do not merge yet`. A requeue with a conductor removes the part (`flowend.settle`).

`steps` is below `finalpr` in the layers, so the command cannot call `finalpr` from `publish_epic`.

## Acceptance criteria

- [ ] `AP design publish` with each story `done` and no open problem removes the marked part and the field `final`.
- [ ] A failed write of the text does not change the result of the publish. The output says why the part stays.
- [ ] Each other word of the text stays.

## Related work

- [Retry and continue until the final pull request is ready](../designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md): the epic of these stories.

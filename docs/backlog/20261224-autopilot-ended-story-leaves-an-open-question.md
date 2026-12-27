---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/conductend.py (mark_ended)
finding_key: autopilot-ended-story-leaves-an-open-question
priority: P3
---
# Cancel the question of an unreadable decision when its story ends

## Evidence

`conductend.mark_ended` calls `conductfix.settled(..., stop=True)` and does not use its result. When the record of the fix decision cannot be read in that pass, `settled` stops the model and does not cancel its open question. The stage becomes `ended`, so no later pass reads that decision.

A check showed it: a story became `failed` while its `ci-failed` record could not be read. The question was still `open` after four more passes, also with the record back. With a readable record, the question is `cancelled`. The user sees a question whose answer has no effect. The end of the flow cancels it (`questions.sweep`).

## Acceptance criteria

- [ ] A story that ends leaves no open question of its fix decision, also when the record cannot be read (`decideask.drop_lost` cancels by the decision ref).
- [ ] The test `test_a_story_that_ends_leaves_no_model_of_an_unreadable_record` also has an open question.

## Related work

- Story 2 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`.

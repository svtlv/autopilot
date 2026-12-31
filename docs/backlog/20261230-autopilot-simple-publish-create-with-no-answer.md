---
worth: yes
added: 2026-12-30
where: cli/autopilot_driver/publish.py
finding_key: autopilot-simple-publish-create-with-no-answer
priority: P2
---
# Keep the create with no answer of a SIMPLE publish until the host shows it

## Evidence

`prhost.open_pr` looks the request up again after a create of a final request with no URL. It raises `prhost.NO_ANSWER` when the host shows none, so the journal `final-request` stays.

`publish.push_run` calls `prhost.create_pr` itself and has no second look up. A create with no answer ends the step `pull-request` with no request, and the block deletes the journal `final-request`. The host can open the request after that.

This comes from a read of the code. No test ran it.

## Acceptance criteria

- [ ] The publish of a SIMPLE run looks the request up after a create with no URL.
- [ ] A create with no answer that the host does not show keeps the journal and gets a new try.
- [ ] A refused create after it also keeps the journal.
- [ ] A test loses the answer of the create and shows the request late.

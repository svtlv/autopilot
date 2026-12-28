---
worth: yes
added: 2026-12-28
where: cli/autopilot_driver/prhost.py
finding_key: autopilot-newer-merged-final-request-is-not-read
priority: P3
---
# Read a newer final request that the owner merged

## Evidence

A merged final request can lack a part. The question then asks the owner for a new request of the epic branch. `prhost.find` replaces a recorded request only with an open one. So when the owner merges the new request before the gate records it, the gate reads the old request again and asks the same question. A manual `design publish` cannot open one more request, because the base has all the commits. The owner can only answer `Stop the flow`. The question and the action now say not to merge the new request before the flow is done. A review of the publish fixes found this; the plan of the publish fixes lets the gate read only the recorded request.

## Acceptance criteria

- [ ] The gate finds a newer merged request of the epic branch into the base when the recorded one lacks a part.
- [ ] It records that request, then checks its parts and its proof.
- [ ] A test merges the new request before the answer `Try again`, and the flow ends with that request.

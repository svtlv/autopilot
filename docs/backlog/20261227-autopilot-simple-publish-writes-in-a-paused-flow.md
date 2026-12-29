---
worth: yes
added: 2026-12-27
where: cli/autopilot_driver/publish.py
finding_key: autopilot-simple-publish-writes-in-a-paused-flow
priority: P3
---
# Stop the publish of a SIMPLE run from writing in a paused flow

## Evidence

`publish.py` refuses a remote write only for a flow in `flows.STOP_STATES`, and only with `guard_stop`. The plan of `flow pause` keeps this rule, so that a fix model can finish its task. But only `conductpush.publish_story` sets `guard_stop`, and only for the run of a SIMPLE flow. A fix model starts `AP publish` itself, with no `guard_stop`, so the rule does not apply to it. A conductor that read the flow as `active` can thus push, and open a pull request, after the flow became `paused`. A pause in the middle of a publish, with no live runner session, gives this case. A security review of the change found this; no test reproduces it.

## Acceptance criteria

- [ ] The publish of the conductor makes no remote write after the flow is `paused`.
- [ ] A fix model can still publish its resolution in a `pausing` flow.
- [ ] A test pauses the flow between the start of the publish and its remote write.

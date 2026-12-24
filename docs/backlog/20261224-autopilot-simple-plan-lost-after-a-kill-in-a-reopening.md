---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/flowreopen.py (_write_record)
finding_key: autopilot-simple-plan-lost-after-a-kill-in-a-reopening
priority: P3
---
# Keep the plan of a new SIMPLE run when a kill stops the reopening

## Evidence

A new run of an ended SIMPLE flow gives the story its run session and its plan. The id of the run is an argument of `reopen`, and `flow.json` does not keep it. So `flow conduct`, which finishes a killed reopening, writes no new run and no new plan. The story keeps the plan of the published run.

This comes from the code. No test or run reproduced it. The window is between the first write and the record write of one launch.

## Fix

Keep the id of the run with the mark `reopening`, and use it when the reopening finishes.

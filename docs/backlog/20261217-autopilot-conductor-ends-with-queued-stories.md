---
worth: yes
added: 2026-12-17
where: cli/autopilot_driver/conductend.py
finding_key: autopilot-conductor-ends-with-queued-stories
priority: P2
---
# Restart the conductor when a blocked story is queued again

## Evidence

Seen on 2026-12-17 in flow flow-20261217-134036-5593 (CLI 1.0.0). At 22:07 the timer of the driver question q10 blocked Story 3, the only active story. Stories 4 to 6 needed it, so they were blocked too. The conductor then found each story done, failed or blocked (`conductend.all_ended`), opened no epic pull request and wrote its record as `done` (`conductrec.FINAL`). The answer to the next question queued Story 3 again (`AP design step 3 --state queued`), which also queued Stories 4 to 6. But `AP change add` was refused ("no conductor at work"), `AP flow conduct` is idle for a `done` record (`conductor.idle_reason`), the watchdog restarts only a record that is not final, and `flow recover` says "no conductor runs it ... runs and publishes each story that is not done by hand". The reason of each timed driver question says "No reply blocks this story only", and the stop path says to queue the story again, but after the end of the conductor a queue starts nothing.

## Acceptance criteria

- [ ] A story that is queued again after the conductor record became done gets a conductor: the record leaves done, or design step starts the conductor, while the epic is not merged.
- [ ] flow recover gives a continue item with AP flow conduct for a done record whose flow has queued stories.
- [ ] A test covers: the last active story is blocked by a timer, the conductor ends, design step queues it again, and the story plans.

## Related work

- None recorded.

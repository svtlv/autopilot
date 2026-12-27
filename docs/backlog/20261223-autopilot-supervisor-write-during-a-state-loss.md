---
worth: later
added: 2026-12-23
where: cli/autopilot_driver/supervisor/core.py (save, event)
finding_key: autopilot-supervisor-write-during-a-state-loss
priority: P3
---
# Keep the supervisor alive when the state folder goes during a write

## Evidence

The supervisor finds a lost state folder in `check_loss` and restores it from the mirror. It does that between two writes only. When the folder goes in the middle of a write (`Supervisor.save` or `Supervisor.event`), the write raises `FileNotFoundError`. `cmd_supervise` then ends the session as `failed` with `supervisor crashed: FileNotFoundError(2, 'No such file or directory')`, and the event `state-restored` never comes.

`LiveLoss.test_a_deleted_state_root_comes_back_and_the_run_ends_done` of `tests/test_autopilot_mirror.py` shows it as `timed out: the report`. At a load average of about 30 to 80 on 4 cores, it failed with this message in 3 of 91 runs. One of them ran the code of commit 5b9ce4b, and the kept `state.json` had the error above. The exact write that raises is not known: a pause of 0.15 s before the rename of `state.json` did not make the failure frequent in 4 runs.

In another of these runs, the clean-up of the test failed with `Directory not empty`, because a process of the session still wrote below the temporary folder.

## Acceptance criteria

- [ ] A write that fails because the state folder is gone goes through `check_loss`, and the run continues with one `state-restored` event.
- [ ] A state folder that cannot be written again still ends the runner (`give_up_state`).
- [ ] A test removes the folder in the middle of a write, with no dependence on the load.

## Related work

- None recorded.

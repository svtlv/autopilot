---
worth: yes
added: 2026-12-29
where: cli/autopilot_driver/supervisor/scan.py (reader)
finding_key: autopilot-output-reader-ends-on-a-state-write
priority: P2
---
# Keep no session `running` after its output reader ends

## Evidence

The supervisor has two threads: the main loop and the reader of the runner output (`reader` in `supervisor/scan.py`). Both change `self.state`. `Supervisor.save` holds `state_lock` while `json.dumps` reads the dictionary, but most changes hold no lock. For example, the code after an answer in `supervisor/prompts.py` sets `answered_at`, `waiting`, `status` and `sent_answer`. When such a change adds a key during a save of the other thread, `json.dumps` raises `RuntimeError: dictionary changed size during iteration`.

**The reader thread fails.** This happened on 2026-12-29 in a run of `OneStorySpendsItsStarts` of `tests/test_autopilot_epic_scenario.py`, at a load of about 10 on 4 cores. `supervisor.log` of the plan session has the traceback: `reader`, `read_line`, `scan_line`, `event`, `save`, `write_json`. The section `plan review round 1` and the answer of the prompt came in the same second.

The reader thread ended, and the supervisor and the runner stayed alive. Then nobody read the output, so the next prompt of the runner never became a question. The session stayed `running` for 8 minutes, until the test was stopped. In a real flow, the story waits with no question, and the pipe of the runner can fill.

**The main loop fails.** This happened on the same day in a run of `NoReply` of the same file, on the base commit `b6a6c43`. The traceback has `process_inbox`, `take_answer`, `deliver` and `save`. The answer `accept` was already sent to the runner, and the runner wrote its plan. But the session ended as `failed` with `supervisor crashed: RuntimeError('dictionary changed size during iteration')`. The conductor then found no plan, and the timer of its question blocked the story. On the branch of the epic gate, the same class failed in the same way in 1 of 9 runs (its state was not kept).

A story of a real flow can stop or be blocked in this way, also with no fault of its own.

**The known cause is corrected.** On 2026-12-30, `Supervisor.save` started to write a copy of the state (`snapshot` in `supervisor/core.py`). So a change in one thread does not make the save of the other thread fail. An error of another kind can still end the reader thread, and nothing watches that.

## Acceptance criteria

- [x] A change of the state in one thread never makes the save of the other thread fail.
- [ ] When the reader thread ends with an error, the session does not stay `running` with no reader.
- [x] A test changes the state during a save, with no dependence on the load.

## Related work

- `20261223-autopilot-supervisor-write-during-a-state-loss.md`: the same two functions, with a lost state folder.
- `20261213-autopilot-epic-scenario-repeated-prompt.md`: the failures of the epic scenario tests. This race is a probable cause of some of them.

---
worth: yes
added: 2026-12-30
where: cli/autopilot_driver/supervisor/core.py:124
finding_key: autopilot-supervisor-state-write-race
priority: P2
---
# Hold the state lock for each new key of the supervisor state

## Evidence

A plan session ended with `Run failed (internal): supervisor crashed: RuntimeError('dictionary changed size during iteration')`. It came one time, in `tests.test_autopilot_termflow` on a busy machine (load about 25). The same test passed when it ran again.

`Supervisor.save` holds `state_lock` while `write_json` reads `self.state`. The reader thread (`scan.py`) and the attempt loop (`core.py`) add keys to `self.state` with no lock, such as `errors`, `models_used`, `router_fallbacks` and `stopped_after`. `json.dumps` with an indent then raises when the other thread adds a key. A small script with two threads gives the same error. The traceback of the crash was not kept, so the key that caused it is not known.

## Acceptance criteria

- [ ] No thread changes the size of `self.state`, or of a dictionary in it, while `save` reads it.
- [ ] A test adds keys in one thread and saves in another one, and no save raises.

## Related work

- [Keep the supervisor alive when the state folder goes during a write](20261223-autopilot-supervisor-write-during-a-state-loss.md): another error of the same write.

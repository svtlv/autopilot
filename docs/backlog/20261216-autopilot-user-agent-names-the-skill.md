---
worth: later
added: 2026-12-16
where: cli/autopilot_driver/updates.py:17
finding_key: autopilot-user-agent-names-the-skill
priority: P3
---
# Rename the `autopilot-skill` User-Agent of the release lookup

## Evidence

`updates.latest_release` sends the header `User-Agent: autopilot-skill` to `api.github.com`. The CLI now runs with no plugin, so the name of a skill is no longer true for the program that sends it.

Story 7 left the value as it is, because a rename is outside its scope. The layout test `MessagesNameNoPluginFile` in `tests/test_autopilot_layout.py` lists it in `PLUGIN_NAME_ALLOWED` with this reason. A new name also needs the CLI version in the header, so a request can be traced to a version.

## Acceptance criteria

- [ ] The header names the CLI and its version (`autopilot-cli/<version>`, from `resources.cli_version()`).
- [ ] The entry `('updates', 'autopilot-skill')` leaves `PLUGIN_NAME_ALLOWED`, and the test still passes.
- [ ] A test of `updates.latest_release` checks the header with a fake `urlopen`.

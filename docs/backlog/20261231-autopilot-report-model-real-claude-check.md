---
worth: yes
added: 2026-12-31
where: cli/autopilot_driver/reportlaunch.py
finding_key: autopilot-report-model-real-claude-check
priority: P2
---
# Check the launch of the report model with a real Claude Code

## Evidence

The report model reads repository text, which is untrusted. So `reportlaunch.FLAGS` starts it with `--safe-mode --strict-mcp-config --tools ""`, and `driver.md` says that it has no tool, no MCP server and no hook. Only tests with a fake `claude` run this launch. They prove the flags, the empty folder and the input. They do not prove what Claude Code does with the flags.

The help text of Claude Code 2.1.358 leaves two points open:

- `--strict-mcp-config`: "Only use built-in MCP servers and those from --mcp-config". So a built-in MCP server can stay, and `--tools ""` names only the built-in tools.
- `--safe-mode`: "built-in tools and plugins ... work normally". So a built-in plugin can stay.

The checks of the administrator settings (`reportlaunch.on_computer`) also ran only with a fake system for macOS, Windows and WSL.

A real start costs money, so no agent and no test does it. The plan of Story 5 of the epic "Let autopilot do all the work of a flow" leaves it to the owner.

## Acceptance criteria

- [ ] A real start with these flags and `--output-format stream-json --verbose` lists no tool, no MCP server and no plugin in its first event. If it lists one, the launch gets the flag that removes it, or no model starts.
- [ ] A small real flow ends as `done`, and its report has the explanation.
- [ ] The start leaves no session and no entry for its temporary folder in the Claude folder or in `~/.claude.json`.
- [ ] On a real macOS and a real Windows computer with no administrator settings, `reportlaunch.on_computer()` is False.

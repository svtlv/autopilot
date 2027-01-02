---
worth: yes
added: 2027-01-01
where: plugin/hooks/bus.sh
finding_key: autopilot-bus-real-cli-checks
priority: P2
---
# Check the team chat and its hook with the real Claude Code and Codex

## Evidence

The tests of the message bus and of its `PostToolUse` hook run with fake tools only. They give the hook an input that the test writes. So they do not prove what a real host does. The hook fields come from the hook documents of Claude Code and from the source of Codex 0.180.0.

A real start costs money, so no agent and no test does it. The epic "Give all autopilot agents a team chat" leaves these checks to the owner.

A message that does not show stops no flow: `autopilot-bus read` still shows it.

## Acceptance criteria

- [ ] With a real Claude Code, an agent of a run gets a direct message after a tool call, one time.
- [ ] With a real Codex, an agent of a run gets it too, also with `codex exec` through ralphex.
- [ ] Codex runs the hook after the `/hooks` trust step. The step is needed again after a plugin update.
- [ ] A real subagent input has `agent_id`, and the main agent input has none. Codex input has `turn_id`, and Claude Code input has none.
- [ ] The hook works on Linux, macOS and Windows.
- [ ] The outbox works with ralphex and Codex, also in its sandbox.
- [ ] `autopilot bus` works by hand on macOS and Windows.
- [ ] `autopilot-bus` works in a run, a decision model and a side task with the real Claude or Codex.
- [ ] `autopilot-bus` works in cmd, PowerShell and Git Bash.

---
worth: yes
added: 2026-12-31
where: plugin/skills/autopilot/references/orchestrator.md
finding_key: autopilot-relay-real-chat-check
priority: P2
---
# Run one real epic with a chat at a low reasoning effort

## Goal

The owner thinks about a task with the chat at a high reasoning effort, and then changes the chat to a low effort for the flow. CLI 1.4.0 and plugin 2.27.0 make the chat only a relay for this purpose. A real chat must show that it works.

## Evidence

`tests/test_autopilot_relay_scenario.py` runs an epic flow and a SIMPLE flow with `AP` commands only. It uses a fake host, a fake runner and fake models, and the test itself acts as the chat. So it proves the commands and their text. It does not prove that a real chat model at a low effort obeys `orchestrator.md`: that it shows the full text of a question with no change, adds no text of its own, and runs no `git` or host command.

The check needs the released CLI and real models, and it costs money. So no agent and no test does it. The epic "Let autopilot do all the work of a flow" leaves it to the owner (open question 8).

## Steps of the owner

1. Install CLI 1.4.0 and load plugin 2.27.0 in a new session.
2. Start a small epic of two or three stories, and accept it.
3. Set the chat to a low reasoning effort. Do not help it.
4. Let the flow run to `done`, and read the final report. Then merge the final request.
5. Read the log of the chat, and compare it with the criteria below.

## Acceptance criteria

- [ ] A test epic runs from the approval to the merged request with a chat model at a low reasoning effort, and the log shows only `AP` commands from the chat.
- [ ] The chat shows the text of each question in full, also a long explanation that the host cuts in the tool output.
- [ ] The chat adds no sentences to an update block, a question or the final report.
- [ ] When the chat does something else, one new backlog item records it with the text of the log.

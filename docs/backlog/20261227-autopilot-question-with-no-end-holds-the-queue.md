---
worth: yes
added: 2026-12-27
where: cli/autopilot_driver/questions.py
finding_key: autopilot-question-with-no-end-holds-the-queue
priority: P2
---
# Keep the timers of the other questions when the first one has no end

## Evidence

Only the first open question of a flow is shown, and its response time starts at that moment. The `run-stopped` question of the conductor has no end. While it is first and nobody answers it, `question shown` refuses each question behind it. Such a question then ends only after `answer_wait` (24 h), not after its own response time. A test with the fixtures of `test_autopilot_conductor_story` showed this: after 1 h the second question was not shown, and after 25 h it took its recommendation. A held question of `question extend --never` and a `draft = never` question do the same.

## Acceptance criteria

- [ ] A question behind a question with no end can be shown, and its response time starts.
- [ ] The question with no end stays open and keeps its ID.
- [ ] A test queues a timed question behind a `run-stopped` question.

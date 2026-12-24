---
worth: yes
added: 2026-12-17
where: cli/autopilot_driver/conductfix.py
finding_key: autopilot-fix-answer-after-last-attempt
priority: P2
---
# Act on the answer of a fix question that used the last attempt

## Evidence

Seen on 2026-12-17 in flow flow-20261217-134036-5593 (CLI 1.0.0). The checks of Story 3 failed twice: first on Windows (decision d13 fixed the tests, `fixed`), then because GitHub gave no macOS runner (decision d14, the second and last attempt of the cycle, settled `asked` with question q9 "Run the macOS check again?"). The timer took "Run the macOS check again". The driver then logged "no fix attempt is left for the event ci-failed of story 3" and asked the limit question q10 (`Stop the flow` or `Try again`) at once. So nothing acted on the answer to q9: no decision model started, and the macOS job did not run again. The timer of q10 then blocked the story. A host capacity fault (a job that no runner took) counts as a failed check and uses a fix attempt, although no code change can help.

## Acceptance criteria

- [ ] An answer to a question of a fix decision (asked) gets one more decision that applies it, also when that decision was the last attempt of the cycle.
- [x] A check that no runner took (GitHub: the job was not acquired by a runner) is run again and uses no fix attempt. (`cicommit`, step `runner` of the retry rule: 2 new starts by default.)
- [ ] Tests cover both cases.

## Related work

- The plan `20261223-give-the-ci-wait-an-end-and-retry-a-job-with-no-runner.md` did the second criterion. A story with no `ci-failed` attempt left is now `blocked` with a problem, and it gets no limit question.

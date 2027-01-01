---
worth: yes
added: 2026-12-13
where: tests/test_autopilot_epic_scenario.py:131
finding_key: autopilot-epic-scenario-repeated-prompt
priority: P3
---
# Keep the NoChat epic scenario alive after a restart of its fake runner

## Evidence

`NoChat.test_each_recommendation_comes_at_its_time_and_free_text_waits` failed on Windows in the CI of pull request 40 on 2026-12-12: `no end of the flow in 600 s`. The second run of the same commit passed. On pull request 39 the test file took 156 s on Windows.

The record of the conductor shows two questions for the one free-text prompt of story 1. Its run session `20261212-054240-run-6c5f` has the prompt at event 3 (`q5`) and again at event 10 (`q6`), with the same hash. The test answers one question only, so the second one waits until the time limit.

A copy of the test with a fake runner that exits with code 1 one time after it reads the answer fails in the same way: the same prompt twice (events 3 and 9), then the time limit. The supervisor restarts the runner, and the fake asks again. So a failed first attempt is the probable cause. What failed on Windows is not known, because the message of the test has no session events. A failed `git add` or `git commit` of the fake is one candidate.

`ToTheEpicRequest` failed two times on 2026-12-24, on a computer with a load of 70 on 4 cores. One failure was on the commit `be39687`. The question was `The plan session ... ended with no plan that the runner can use`, one time for story 1 and one time for story 2. Two other runs on the same computer passed. The cause was not known, because the test prints no session events. `NoReply` failed with the same question for story 2 on 2026-12-29, and its cause was a race in the supervisor: one thread added a key to the state while another thread saved it. The save raised an error, and the session failed or lost its output reader. So this race is the probable cause here too. It is corrected now: a save writes a copy of the state, and a lost output reader starts the runner again.

`OneStorySpendsItsStarts` failed there too: two decisions of a prompt were missing. With a timer of 20 seconds it passed. It failed again on 2026-12-29 at a load of about 10 on 4 cores, and the cause is known now. The runtime wait of the test was 2 seconds, so the supervisor answered a prompt itself after 6 seconds (`SAFETY_FACTOR` in `supervisor/prompts.py`). A conductor that came later started no decision for it. A test run that held the conductor for 9 seconds at the draft of story 2 gave the same failure with no load. The test now uses a timer of 20 seconds, and the class runs alone (`ALONE` in `scripts/run_tests.py`). Other work on the computer can still make the conductor late. `LargerThanTheOldLimit` did not end in its 900 seconds.

## Acceptance criteria

- [ ] When the time limit passes, the test prints the events and the last output of each session that did not end
- [ ] The fake runner asks its free-text prompt once: after a restart it uses the answer that it has in `FAKE_REPLY`
- [ ] The cause of the failed attempt on Windows is found, or the fake tries its Git command again
- [ ] The test passes with one simulated failure of the fake runner

## Related work

- None recorded.

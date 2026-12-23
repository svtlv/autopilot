# Story 1: Remove the worker flags and the claim step

## Overview
Remove the old chat-worker path from the driver (`cli/autopilot_driver/`). No command takes `--worker` after this plan. `flows.claim` loses its `step`, and an old chat-worker claim ends at the first conductor claim. The plugin goes to 2.4.0 one time, because `driver.md` changes. The minimum CLI stays 1.0.0.

This is story 1 of the epic `docs/designs/completed/20261217-run-the-side-work-of-the-user-in-a-routed-background-subagen.md`. It fixes backlog items 67 and 68.

## Context
- Files involved (driver): `cli.py`, `flows.py`, `watch.py`, `switchreport.py`, `flowcmd.py`, `flowwatch.py`, `flowtext.py`, `waiting.py`, `recover.py`, `questions.py`, `routing.py`, `grouped.py`, `chataccount.py`, `backlog.py`, `epicmerge.py`, `steps.py`, `publish.py`, `designstart.py`.
- Files involved (docs): `plugin/skills/autopilot/references/driver.md`, `docs/backlog/` (items 67 and 68 and their `README.md` lines), `README.md`, `plugin/README.md`.
- Files involved (version): `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, `metadata.version` of the five `plugin/skills/*/SKILL.md`, the table of `README.md`.
- Files involved (tests, the real sites): `tests/test_autopilot.py` (`next_of(worker)` near line 1635, `next_text(..., 'story-1')` near line 981), `test_autopilot_lost_report.py` (`worker=` in `Namespace`), `test_autopilot_routing.py` (`kind='watch'` at lines 148-162), `test_autopilot_layout.py` (the `--worker` checks near lines 1854 and 1900-1906, the `route-agent` checks at lines 614-651, the flag comparison near lines 277-283), `test_autopilot_release.py` (`OLD_PHRASES`), `test_autopilot_recover.py` (the helper `claim(flow, worker, stage, step)`), `test_autopilot_flowwatch.py` and `test_autopilot_idlewake.py` (calls of `flows.claim`), `test_autopilot_flows.py` (claim and status cases), `test_plugin_contract.py` (`CONTRACT`), `test_backlog_items.py`, `test_release_versions.py`, `test_agents_md.py` (lines 510-512).
- The files `test_autopilot_switch.py`, `test_autopilot_grouped.py`, `test_autopilot_questions.py` and `test_autopilot_kill.py` have no `--worker`, `worker=` or `with_lease` use. Run them only if a code change touches what they test. There are no `wait --worker` or `question wait --worker` cases: grep shows `--worker` only in `test_autopilot_layout.py` and `test_autopilot_release.py`.
- Keep: `flows.worker_lease`, `flows.renew_lease`, `worker.json` and `conductlease.py`. The conductor claim `driver` uses them. Keep `question add --from LABEL`: it is not a `--worker` flag.
- Related patterns: `AGENTS.md` rules "Skill Conventions" (Contract, Worker guard), "Plan Rules" and "Release Pipeline" (later plugin release).
- Dependencies: none.

Decisions settled in this plan:
- Old claims end in `flows.claim` itself. A claim of a label ends every other active claim of the flow (state `released`, `ended` time). The conductor is the only caller, so this ends an old chat-worker claim at the first conductor claim. No new module and no import of `conductrec`. A test that records two active claims of two labels in one flow must change (see Task 3).
- `flowcmd.settle_stop` ends an active claim when no live session is left. The old test (`step_id(w.get('step')) not in live`) is dead, because each claim has no step. `driver.md` says this in the `flow stop` row.
- `flows.status` shows no `step` in its `claims`. An old `flow.json` that holds a `step` in a claim stays valid: nothing reads it.
- `flows.claim` sets `stage = 'steps'` only for a step, and `STAGES` has no `steps`. With no step, the claim sets the stage that the caller gives. No other reader tests `stage == 'steps'` (Task 3 greps again to confirm). An old `flow.json` with `stage: steps` stays valid.
- The `relay:` line of `next_text` (a queue session) names a worker label: `question add --flow F --from <worker> ...`. With no worker label, the line has no use, and no chat relays a prompt. Remove the line, and its `recommend` and `details` locals if nothing else reads them. `driver.md` loses the `relay:` text in the `next` row and the `relay:` example near line 746. `question add --from` stays for the conductor and the decision models.
- A document of `plugin/` may keep the text "no `--worker`" only inside a test guard. `driver.md` states the removal without the flag text (it says "no worker flag"), so `grep -rn -- '--worker' cli plugin` finds nothing.
- Open question 1 (which check shows that a later story does not raise the plugin again): `tests/test_release_versions.py` pins `PLUGIN_VERSION = '2.4.0'`. It checks both manifests, the `metadata.version` of the five skills and the table of `README.md` against that pin. `scripts/validate_plugins.py` checks that the two manifests agree. A later story that raises the version must edit the pin, so the change shows in review. Add no new check. Later stories keep 2.4.0.
- The numbers of `docs/backlog/README.md`: story 2 also removes items and renumbers that README. Keep the other numbers as they are (a gap is allowed, and `test_backlog_items.py` does not check numbers). A merge conflict on those lines is expected.

## Development Approach
- **Testing approach**: Regular (code first, then tests). Update the tests and the text of `driver.md` of the removed behavior in the same task, because the layout tests compare `driver.md` with the parser.
- Complete each task fully before moving to the next.
- **Test rule for every task**: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. Import `tests/autopilot_fence.py` as the other tests do.
- After each task, run only the test files of the changed modules (`python3 -m unittest tests.test_<module>`), and `tests.test_autopilot_layout` for each task that changes the parser or `driver.md`. Run the unit run (`python3 scripts/run_tests.py`) once, in the last task. Do not run `--all` or `--integration`.
- Fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/` with one index line in `docs/backlog/README.md`, and do not fix it.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Remove `--worker` from the commands

**Files:**
- Modify: `cli/autopilot_driver/cli.py`, `flows.py`, `watch.py`, `switchreport.py`, `chataccount.py`, `grouped.py`, `backlog.py`, `epicmerge.py`, `steps.py`, `publish.py`, `designstart.py`, `flowcmd.py`, `questions.py`, `recover.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (the `--worker` texts)
- Modify tests: `tests/test_autopilot.py`, `test_autopilot_lost_report.py`, `test_autopilot_flowwatch.py`, `test_autopilot_layout.py`, `test_autopilot_release.py`, `test_plugin_contract.py`

- [x] remove each `--worker` argument in `cli.py` (`next`, `wait`, `question wait`, `design check`, `design start`, `design step`, `design worktree`, `design merge`, `design publish`, `publish`, `backlog add`) and the `--flow` help text that names it (`the flow of --worker`)
- [x] remove `flows.with_lease` and each `with with_lease(...)` call of the commands above (keep their bodies)
- [x] in `watch.py`, remove the `worker` parameter of `watch`, `cmd_next`, `cmd_wait`, `next_text` and `loss_lines`, the `worker-seen.json` cursor (`seen_file`), the `worker.json` watch lease of `next --worker` and its `worker_lease(... 'watch')` call, and the `--worker` part of the "run again" lines (near lines 383 and 407). Keep the read of `worker.json` in `watch-status` (`worker_watched`): the conductor writes it
- [x] in `next_text`, remove the `relay:` line of a queue session (see "Decisions settled") and the locals that only it reads
- [x] in `switchreport.py` and `chataccount.py`, remove the `worker` of `SessionSwitch` (the claim branch of `may_run` and the `--worker` text of the `next:` line, near line 221)
- [x] update each docstring that names `--worker` so `grep -rn -- '--worker' cli` finds nothing: `grouped.py` (line 8), `chataccount.py` (line 37), `switchreport.py` (lines 10 and 165), `watch.py` (lines 163, 284 and 401), `publish.py` (line 183), `flowcmd.py` (line 327), `recover.py` (line 220), `flows.py` (the docstring of the lease helper, near line 568, and its `die(f'--worker ...')` text) and `cli.py`
- [x] keep `question add --from`, `flows.worker_lease` and `flows.renew_lease`
- [x] in `driver.md`, remove the `--worker LABEL` row (grep for it) and each `--worker` text of `question wait`, `next` (the plain-lines clause, the "With `--worker LABEL`..." sentences, the `relay:` sentence), `wait`, "ACCOUNT CHANGED", the line near 611, the `relay:` example near line 746 and the grouped-updates table row `next --worker`; update the `watch.py` row of the module table
- [x] update the tests: `test_autopilot.py` (`next_of` loses `worker`, `next_text(..., 'story-1')` near line 981 loses the argument, and a queue-prompt case that checks the `relay:` line checks that it is gone), `test_autopilot_lost_report.py` (`worker=` in `Namespace`), `test_autopilot_flowwatch.py` if it names the removed lease, `test_autopilot_layout.py` (the assert `with `--worker` they stay plain lines` near line 1854 and the flag comparison near lines 277-283), `test_autopilot_release.py` (`OLD_PHRASES`) and `CONTRACT` of `test_plugin_contract.py`; keep each `assertNotIn('--worker', ...)` guard
- [x] keep a test that `next` still holds the chat watcher lease and moves `seen.json`
- [x] add a test that `next`, `wait` and `question wait` refuse `--worker` (argparse error) in a temp state folder
- [x] run `python3 -m unittest tests.test_autopilot tests.test_autopilot_lost_report tests.test_autopilot_flowwatch tests.test_autopilot_layout tests.test_autopilot_release tests.test_plugin_contract` - must pass before task 2

### Task 2: Remove the type `watch` from `route-agent`

**Files:**
- Modify: `cli/autopilot_driver/routing.py`, `cli/autopilot_driver/cli.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (the `route-agent` row and each text of the `watch` rule)
- Modify tests: `tests/test_autopilot_routing.py`, `tests/test_autopilot_layout.py`, `tests/test_plugin_contract.py` (if its `CONTRACT` entry names the type)

- [x] remove `watch` from `TYPES`, delete `watch_route`, the `kind == 'watch'` branch and the `watch` check in the event route; update the module docstring
- [x] change the `--type` choices and help of `route-agent` in `cli.py` to `plan|run|review`
- [x] in `driver.md`, update the `route-agent` row: types `plan|run|review`, no `watch` rule, no mention of the old item that removes the command (the layout test near line 637 asserts `watch\|plan\|run\|review` in `driver.md`)
- [x] update the tests: `test_autopilot_routing.py` (remove the `watch` rule cases at lines 148-162; add a test that `--type watch` is refused), `test_autopilot_layout.py` (the loop over `('watch', 'plan', 'run', 'review')` near line 625, the assert on `['plan', 'review', 'run', 'watch']` near line 636, the assert on `watch\|plan\|run\|review` near line 637 and `test_the_watch_rule_is_in_the_references` near line 647: change them to the three types, and replace the last test with a check that no reference names the `watch` rule)
- [x] run `python3 -m unittest tests.test_autopilot_routing tests.test_autopilot_layout tests.test_plugin_contract` - must pass before task 3

### Task 3: Remove the claim step and end old claims

**Files:**
- Modify: `cli/autopilot_driver/flows.py`, `waiting.py`, `flowwatch.py`, `recover.py`, `flowtext.py`, `flowcmd.py`, `questions.py`, `conductlease.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (the `flow status` row, the `flow stop` row, the module table rows of `flows.py` and `flowcmd.py`, and the rule that a claim of another label ends at the first conductor claim)
- Modify tests: `tests/test_autopilot_flows.py`, `test_autopilot_recover.py`, `test_autopilot_flowwatch.py`, `test_autopilot_idlewake.py`, `test_autopilot_conductor.py`, `test_autopilot_layout.py`

- [x] change `flows.claim(flow, worker, stage)`: no `step`, no step check, no `stage = 'steps'` branch. When it records an active claim, it ends every other active claim of the flow (`state='released'`, `ended`). Update its docstring (it names `steps` for a step), and change the error text `--worker is empty` (flows.py line 197) to say "worker label is empty"
- [x] remove the `step` key from the `claims` of `flows.status` and `flows.lapsed_workers` (and the `lapsed` dict); update the docstring of `lapsed_workers`
- [x] run `grep -rn "'steps'" cli` and `grep -rn "stage" cli | grep steps` and confirm that no other reader tests `stage == 'steps'`; remove each reader that the grep finds
- [x] remove `waiting.waiting_stories` and its use in `flowwatch.py` (the tag of a session then takes only the question of the session)
- [x] remove the claim fallback of `recover.Flow.story_of` (and its `workers` field if nothing else reads it), the claim fallback of `questions.question_story`, `flowtext.place_of` (the `QUIET WORKER` line shows the stage only) and the step test of `flowcmd.settle_stop` (a claim ends when no live session is left)
- [x] update the callers of `flows.claim` in `conductlease.py` if the signature needs it
- [x] in `driver.md`, update the `flow status` row (line 78): `claims` lists `worker`, `stage`, `state` and `claimed_iso` with no `step`, and `stage` no longer says "`steps` while design steps run"; update the `flow stop` row (a claim ends when no live session is left), the module table (`flows.py`, `flowcmd.py`) and state that a claim of another label ends at the first conductor claim
- [x] update the tests: the helper `Recover.claim` of `test_autopilot_recover.py` passes no step (line 75); remove the step cases; check each test that records two active claims of two labels in one flow (`test_autopilot_flowwatch.py` lines 359 and 424, `test_autopilot_idlewake.py` line 100) and change it for the new rule; add a test that a claim of the label `driver` ends an old active claim of a chat-worker label (`released`, in a temp state folder); add a test that `flow status` shows no `working` chat worker after the first conductor claim and no `step` in a claim
- [x] run `python3 -m unittest tests.test_autopilot_flows tests.test_autopilot_recover tests.test_autopilot_flowwatch tests.test_autopilot_idlewake tests.test_autopilot_conductor tests.test_autopilot_layout` - must pass before task 4

### Task 4: Remove the backlog items and check the remaining texts

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md` (only a text that the checks below find)
- Modify: `tests/test_autopilot_layout.py`, `tests/test_autopilot_release.py`, `tests/test_plugin_contract.py`, `tests/test_backlog_items.py`
- Delete: `docs/backlog/20261216-remove-the-worker-flags-of-the-chat-commands.md`, `docs/backlog/20261216-remove-the-step-of-the-claim-and-end-old-worker-claims.md`
- Modify: `docs/backlog/README.md`

- [x] remove backlog items 67 and 68 (files and README lines); renumbered the last two items to 67 and 68, because `test_backlog_items.py` and `test_autopilot_release.py` need a list with no gap
- [x] run `grep -n -- '--worker\|worker-seen\|with_lease' plugin/skills/autopilot/references/driver.md` and remove each text that is left; the grep must find nothing
- [x] update the tests that check these texts or lists: the backlog list of `test_backlog_items.py`, any `CONTRACT` entry that no document uses, and each layout or release guard that still names a removed item; keep each guard that forbids `--worker` in a plugin document
- [x] run `python3 -m unittest tests.test_autopilot_layout tests.test_plugin_contract tests.test_backlog_items tests.test_autopilot_release` - must pass before task 5

### Task 5: Raise the plugin to 2.4.0

**Files:**
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, `plugin/skills/*/SKILL.md` (five files, `metadata.version`), `README.md` (table and the diagram line), `plugin/README.md` (the status line of "Install" and a new section "What Is New in 2.4.0"), `tests/test_release_versions.py`, `tests/test_agents_md.py`

- [x] set `2.4.0` in both manifests, in the `metadata.version` of the five skills, in the table of `README.md` (the plugin row, the diagram line and the plugin row of the skills table) and in the install status of `plugin/README.md`; keep `plugin/scripts/cli-versions.json` as it is (minimum CLI 1.0.0)
- [x] add a short section "What Is New in 2.4.0" above "What Is New in 2.3.0" in `plugin/README.md`: no `--worker` flag, no `watch` type of `route-agent`, an old chat-worker claim ends at the first conductor claim, the minimum CLI stays 1.0.0
- [x] in `tests/test_agents_md.py` (lines 510-512), change the manifest assertion to `2.4.0` (`manifest['version']`); keep `plugin 2.3.0` in the first-release steps, because `AGENTS.md` holds that text as history and this plan does not change it
- [x] set `PLUGIN_VERSION = '2.4.0'` and its docstring in `tests/test_release_versions.py`; this pin is the check for open question 1
- [x] run `python3 scripts/validate_plugins.py` and `python3 -m unittest tests.test_release_versions tests.test_plugin_find_cli tests.test_agents_md` - must pass before task 6

### Task 6: Verify acceptance criteria

- [x] run `grep -rn -- '--worker' cli plugin` and confirm no command and no document of `plugin/` names the flag (history texts in `docs/` stay, and `assertNotIn` guards in `tests/` stay)
- [x] confirm `flows.claim` has no `step` and the dead readers are gone (`waiting_stories`, `place_of`, the claim fallback of `story_of`, the step test of `settle_stop`)
- [x] run the unit run: `python3 scripts/run_tests.py` (1368 of 1369 tests pass; `test_plugin_calls_cli` fails only under a machine load near 30, also on the commit before this plan, and passes with a longer finder time limit; recorded as backlog item 69)
- [x] run `python3 scripts/validate_plugins.py`

### Task 7: Update documentation

- [x] check `README.md` and `plugin/README.md` for a text that names `--worker` or the old claim step; fix it (nothing to fix: only the new 2.4.0 text names them)
- [x] update `AGENTS.md` only if a rule names the removed code (the conductor rules name `flows.worker_lease`, which stays; its first-release text names plugin 2.3.0 as history and stays)

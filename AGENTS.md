# Autopilot

This repository holds Autopilot: a CLI driver (`cli/`) and the plugin for Claude Code and Codex (`plugin/`) that starts and watches it. The plugin holds the skills and the documents that the skills read. The driver runs each step of a flow in the background.

## Repository Layout

```
autopilot/
├── cli/
│   ├── autopilot           # Launcher for POSIX: finds Python 3.9+ and runs autopilot.py
│   ├── autopilot.cmd       # Launcher for Windows: the same
│   ├── autopilot.py        # Entry point: imports autopilot_driver.cli.main
│   └── autopilot_driver/   # The driver package; data/ holds its own text, templates and VERSION
├── plugin/
│   ├── .claude-plugin/plugin.json  # Claude Code manifest
│   ├── .codex-plugin/plugin.json   # Codex manifest, skills: "./skills/"
│   ├── hooks/              # hook.sh and hooks.json (UserPromptSubmit, Stop and SessionStart)
│   ├── scripts/            # find_cli.py (the finder) and cli-versions.json (the CLI versions that the plugin accepts)
│   ├── skills/             # The five skills; references/ hold the documents
│   └── README.md           # Plugin documentation
├── .claude-plugin/
│   └── marketplace.json    # Claude Code marketplace
├── .agents/plugins/
│   └── marketplace.json    # Codex marketplace
├── .github/workflows/      # tests.yml: CI on Ubuntu, macOS and Windows; release.yml: the release pipeline
├── .ralphex/
│   ├── config              # Plan runner settings: claude_args holds the --doc list
│   └── scripts/codex-agrouter.sh  # Codex wrapper: its docs array
├── docs/
│   ├── backlog/            # Deferred work, one file per item, with a README.md index
│   ├── designs/            # Epics (multi-plan designs); never inside docs/plans/
│   ├── plans/              # Plans for the plan runner
│   ├── releases/           # Release notes of the CLI, one file per tag (`v1.0.0.md`); the release job reads `docs/releases/<tag>.md`
│   └── upgrade-from-2.2.1.md  # Recovery steps for a user of the 2.2.1 plugin; the notes of 1.0.0 (`docs/releases/v1.0.0.md`) hold a copy of them
├── scripts/                # validate_plugins.py, run_tests.py (unit run; --all in CI), trace_home_reads.py, build_release.py, install.sh, install-windows.ps1, make_legacy_fixture.py (makes the 2.2.1 fixture)
├── tests/                  # python3 scripts/run_tests.py (unit); --all: every test
│   ├── legacy_state.py     # Loader of the 2.2.1 fixture: restore(dest) makes a live copy
│   ├── fixtures/ci/         # Recorded answers of GitHub and GitLab for the CI wait: public data only, cut to the fields that the driver reads
│   └── fixtures/legacy_221/  # State folder of the real 2.2.1 driver; only scripts/make_legacy_fixture.py writes it
├── AGENTS.md               # This file
├── CLAUDE.md               # Includes AGENTS.md
└── README.md               # Overview
```

Keep epics out of `docs/plans/`: the plan runner reads every file there as a plan.

The driver reads no file of `plugin/`. Its data files (the decision model, the design format, the wrapper templates and the `VERSION` file) are in `cli/autopilot_driver/data/`, and `cli/autopilot_driver/resources.py` reads them.

The plugin reads no file of `cli/` and runs no file of the checkout. It calls the installed `autopilot` command, which `plugin/scripts/find_cli.py` finds and checks against the range in `plugin/scripts/cli-versions.json`. A marketplace install takes only `plugin/`.

## Skill Conventions

These rules apply to all skills in `plugin/skills/`:

- **Description (frontmatter):** Use third person with specific trigger phrases: `"This skill should be used when the user asks to 'create X', 'fix Y'..."`.
- **Body:** Write in the imperative or infinitive form (`To do X, run Y`). Never use the second person (`You should...`).
- **Length:** Keep `SKILL.md` lean (1,500–2,000 words). Move detailed reference material to `references/` files.
- **Progressive disclosure:** `SKILL.md` covers the workflow. The `references/` files hold detailed API docs, patterns and examples.
- **User-invoked skills:** Include `argument-hint` and `allowed-tools` for Claude slash commands. Codex uses `$skill-name` and its available tools. Keep shared instructions usable without the Skill or AskUserQuestion tool of Claude. Store version information under `metadata`.
- **Reports:** Link each report for the user to "Reports for the User" in `plugin/skills/autopilot/references/report.md`. Add a new report to that table.
- **Worker path:** No document under `plugin/skills/` names the old worker path: the conductor runs each step.
- **CLI calls:** A skill finds the CLI only through the finder: it runs `find_cli.py where` once, from the active skill folder, and then runs the printed absolute path as `AP`. No skill or document of `plugin/` names `cli/autopilot.py` or any other `python3 <path>` form. A hook runs only the path of the finder (`find_cli.py run hook <event>`). Read the accepted CLI versions only through the finder.
- **Contract:** Each CLI command or option that a document of `plugin/` uses has an entry in `CONTRACT` of `tests/test_plugin_contract.py`. Add the entry in the same change as the document. The test fails on a use with no entry and on an entry with no use.
- **Host capabilities:** Resolve helper paths from the active skill location. Use the host-native shell, file, question and asynchronous-process tools. Do not assume that Claude background-task notifications exist in Codex.

## Plan Rules

- A test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A shell command that runs the driver also runs in a new `mktemp -d` folder, with the isolation variables of "Autopilot Test Isolation".
- Fix a small issue inside the scope of the plan now. Record any other real issue as one file in `docs/backlog/` (format in `docs/backlog/README.md`) with one index line in `docs/backlog/README.md`, and do not fix it.

## Python Version

`.python-version` holds the development Python. CI runs only that version (`python-version-file` in `.github/workflows/tests.yml` and `.github/workflows/release.yml`); change it only when the project moves to another Python. Keep helpers backward compatible with the documented minimum (`Python 3.9+`): `tests/test_autopilot_layout.py` parses the autopilot driver as Python 3.9. A skill that runs a Python helper tells the user to update Python to the latest stable version when the helper fails with a Python error.

## Path Portability

Never hardcode absolute paths inside hook commands or MCP server configs. Hook commands may use `${CLAUDE_PLUGIN_ROOT}` (also supplied by Codex for compatibility). Scripts should accept `${PLUGIN_ROOT}` first and fall back to `${CLAUDE_PLUGIN_ROOT}` or their own file location. Skill shell commands must resolve helpers from the active skill path because these environment variables are not guaranteed outside hooks. Codex hooks require trust review in the host before running.

The finder is the one place that finds the CLI. `hook.sh` only finds a Python and starts `plugin/scripts/find_cli.py run hook <event>`: the shell never sees the path of the CLI. The finder follows the lookup rules of `toolcheck.lookup`: it searches the absolute `PATH` folders and the install folders, and it skips a relative or empty `PATH` entry, a folder in the repository, a link into the repository and, on Windows, the current folder. It never runs a file of the checkout. It uses the standard library only and runs on Python 3.9 (`tests/test_autopilot_layout.py` parses it as 3.9). `plugin/scripts/cli-versions.json` is the one file that holds the accepted range of CLI versions. Change it only with the finder tests (`tests/test_plugin_find_cli.py`), and only when the plugin works with the new range.

## Large Helper Scripts

The driver started as one file and grew into a package beside a thin entry point. Keep this shape for any helper script that grows large:

| Entry point | Package |
|---|---|
| `cli/autopilot.py` | `autopilot_driver/` |

- Keep the entry file at its old path: hooks, wrappers, briefings and detached processes start it. It only imports the package's `cli.main` and calls it; it defines no functions.
- Start every process of the driver with `sys.executable` and the `.py` entry file (`common.SCRIPT`). The launchers `cli/autopilot` and `cli/autopilot.cmd` are for the user and for text (`common.LAUNCHER`, `hooks.AP`): never put a launcher in an argument list or a call of `subprocess`. `tests/test_autopilot_launcher.py` lists each use of the two constants. Keep `cli/autopilot` at LF and mode 100755, and `cli/autopilot.cmd` at CRLF (`.gitattributes`).
- Give the package a name that differs from the entry file. A package named `autopilot` would hide `autopilot.py` on `import autopilot`.
- Split the package by concern into small modules without import cycles. Keep the standard library only.
- In `autopilot_driver/`, add each new module to the Code Layout diagram and table in `plugin/skills/autopilot/references/driver.md` at its import level. Write state files only through `common.atomic_write`, `write_json`, `append_jsonl` and `make_dirs`; a test fails on a raw state write outside `common`.
- In `autopilot_driver/`, add each new flow or session record that must survive a lost state folder to `mirror.MIRRORED`; a folder of subfolders of plain files (such as `decisions/<id>/`) goes into `mirror.NESTED`. Call `common.on_removed(path)` before the driver deletes a mirrored file or a session folder. Call `common.on_missing(folder)` before the driver treats a missing `flow.json` or `session.json` as unknown. When one mirrored file can be lost while its `flow.json` or `session.json` exists, call `common.on_lost(path)` before the driver reads it as empty (`retry._load`).
- In `autopilot_driver/`, a new path that restarts, moves or wakes a flow skips a `done` flow: test `flows.QUIET_STATES` or `flowdone.flow_finished`.
- In `autopilot_driver/`, each path that opens an ended flow for new work uses `flowreopen`: call `blocker` first, with no lock, and then `reopen` (`flowreopen.due` and `flowreopen.ended` say when). A new question is the one other way: `flowdone.reopen` changes `flow.json` only. One exception to the rule of a `done` flow: the watchdog goes on with a `done` flow that has the `reopening` mark.
- In `autopilot_driver/`, `flow stop` and `flow pause` hold a flow (`flows.HELD_STATES`: `stopping`, `stopped`, `pausing`, `paused`). Only `flow resume` (`flowresume`) opens a held flow: `flowreopen` refuses one, and nothing restarts, moves or wakes it. A new reader of the state that must also hold a paused flow tests `HELD_STATES`, not `STOP_STATES`.
- In `autopilot_driver/`, a new wait of a runner calls `pause_stop` (`supervisor/pause.py`) or waits through `sleep_interruptible`, else a flow stays `pausing`.
- In `autopilot_driver/`, only `AP stop` of the user (`control.cmd_stop` with `--by user`) writes the mark `owner-stop.json`, and `flow resume` skips that session. A stop of the driver never passes `owner=True`.
- In `autopilot_driver/`, a session that `flow resume` cannot handle now (busy) stays in the mark `resuming`. The conductor tries it on each pass (`flowresume.settle`) and runs no stage until the mark is empty.
- In `autopilot_driver/`, `flow resume` makes old answers obsolete (`superseded` of `flow.json`, chosen by `conductrec.obsolete`). A new reader of a stop answer skips these ids (`conductrec.superseded`). A new saved question id gets its drop rule in `flowresume` (`drop_questions`; for a decision record, `decideask.reask`).
- In `autopilot_driver/`, a decision model (session kind `decide`) has no ralphex runner, no usage limit and no story `step`. A new path of the watchdog, `resume`, `flow recover`, the account switch or the supervisor that assumes one of them handles this kind (`decidelaunch.is_decide`, or the `decision` key of its meta).
- In `autopilot_driver/`, a decision model start routes in `decide.new_start` only (`decideroute.route_start`), and nothing else caches a route. A test that starts a decision uses `tests/autopilot_route.py` (no router, no call, no line) unless it tests the route: that test uses a fake agrouter.
- In `autopilot_driver/`, a past decision whose record cannot be read never ends the conductor ("A Lost Decision Record" in `driver.md`). Read a past record with `decidestore.read_safe`, or with `decidelost.read_current`, which follows the pointer `replaced.json` first. `read_record` raises: only the debug commands and a caller that takes the error use it. A caller of `decide.advance` handles three more states. `unreadable`: it waits, also when it stops or abandons the decision. `closed`: it goes on and stops no story. `unrecovered`: it calls `conductstop.unrecovered`, which blocks a story of `steps` only and asks one driver question for each other one. To ask "is it over?", test `decidestore.ENDED`, not only `settled`. Only `decidelost.recover` replaces a lost decision, one time for each record, and it never guesses an answer. A stop answer that the user gave while the record could not be read stops the flow, and no model starts (`decidelost.stop_answer`). The id of a new decision comes only from `decidestore.next_id`, so a caller of a lost decision never follows another one. The driver question of a decision comes only from `decideask`. A decision with the field `recovery` that gives up asks none: `decidelost.ask` asks the one question of the lost decision. A new field of a decision that must survive a lost record goes into `starts.json`, `job.md` or the pointer.
- In `autopilot_driver/`, the job of the findings question of a plan review holds all findings with their full text, in the section "Review Findings" (`decidejob.findings_section`). The driver never cuts this list. When it is not available or is over `decidejob.FINDINGS_LIMIT`, no model starts (reason class `findings`). A new path that starts a decision for such a prompt, or writes its job again, passes the findings: from `decidejob.findings_of` for an open prompt, else from `decidejob.read_findings`.
- In `autopilot_driver/`, the decision starts are counted for each story (`decidebudget.story_starts`, limit `story_decision_starts` of `[limits]`), and the decisions of no story (the design and the flow) are one more group. A new path that starts a decision checks `decidebudget.starts_left` first. A story with no start left starts no model and sends no trivial prompt to the user (`conductanswer.no_start`). A timer never stops the whole flow: a new path that takes a stop answer calls `conductstop.stop_story`, which blocks one story. Only the stop answer of the user stops the flow.
- In `autopilot_driver/`, no question holds a flow with no end, except the question of a stopped run (`run-stopped`). That question has no recommended option and no timer (`questions.add` with `never`), also in a SIMPLE flow, and only an answer of the owner pauses the flow. Only a question of a story of `steps` recommends the stop answer (`conductstop.timer`, `decidebudget.timed`), and its timer blocks that story only. Each other question (the SIMPLE story, the epic story, the epic step, the design stage, a decision with no story) recommends the option that lets the flow go on: `EPIC_ASKS` of `conductasks`, `conductstory.recommended`, `decideask.option`. A timer takes this option one time for each subject and question (`taken` of `conductor.json`), so a new ask path reads `conductrec.is_taken` before it asks. When the mark is set, or no option helps (`epic-user`, `run-budget`, a text prompt), the part ends through `conductgiveup.give_up`: one problem, and the flow ends `incomplete`. A question with no option says this in its reason (`decidebudget.no_option`). `askdeadline.expire` ends each open question after `answer_wait`, also with no watcher and with `recovery = never`. Only the list of `askdeadline.held` waits for the owner. Nothing ends in a held flow: a new path that ends a question reads `HELD_STATES` under the queue lock, and `flow resume` starts each time again.
- In `autopilot_driver/`, a new limit of a step (a count of tries, a delay or a wait) goes through `retry`, never through a new constant. The user sets it in `[limits]`. Add the key to `EFFECTIVE` and `ABOUT` in `retrykeys.py` when code reads it: `doctor` and the config template say that each other key has no effect. `ciwait` stays below `retry`, so it takes its limits as parameters. The tables of `[limits]` are in `retrykeys.py`. A wait with no entry in `retry` records its next try with `retry.note_next`. A new allowance or counter of `conductor.json` gets its reset rule in `flowreopen`. The limits in force are `retries`, `retry_delay`, `wait`, `story_decision_starts`, `decision_retries`, `decision_retry_delay`, `decision_wait`, `fix_retries`, `fix_retry_delay`, `runner_retries`, `runner_retry_delay`, `runner_wait`, `ci_wait`, `no_checks_wait`, `host_retries`, `host_retry_delay`, `record_retries`, `record_retry_delay`, `plan_retries`, `design_retries`, `run_retries`, `conductor_retries`, `conductor_retry_delay`, `agent_wait`, `agent_exit_wait`, `usage_wait`, `login_wait`, `network_wait`, `publish_retries`, `publish_retry_delay`, `worktree_retries`, `worktree_retry_delay` and `answer_wait`. `watchdog.MAX_RESTARTS` is still a constant.
- In `autopilot_driver/`, a long wait of a session starts at its first loss (`supervisor/waits.py`, `lost` in `state.json`). A new runner or a repeated error never restarts it. Add a new sign of work to `WORK` or `network.PROGRESS`. A session solves no `network` problem of the conductor (`retry.NETWORK_CAUSES`).
- In `autopilot_driver/`, a new publish, merge or push path of the conductor calls `conductpush.went_through` after a success, and a refusal goes through `conductpush.offline` or `no_network`, with the cause `publish` or `merge`.
- In `autopilot_driver/`, the supervisor ends an agent process only on the answer of `agentproc.look`, and each doubt gives `works`. Never find the agent by the text of a command line, and never end the runner. A new agent CLI needs its name, session options and end form in `agentproc`.
- In `autopilot_driver/`, only an accepted answer grants decision starts above `story_decision_starts`. The `grant` of the decision record holds the question, its author and the starts (`fixtries`, `decidebudget.granted`), and only an answer of the owner adds starts. A timer answer adds one fix attempt for each event of a story (`allowance` of the story record), and no start. A new cycle keeps `allowance`, and only a requeue clears it. A new path that starts a fix attempt goes through `fixtries.permit`.
- In `autopilot_driver/`, only `openmerge` aborts a merge that can hold work, and only after it saved the work and verified the copy (`save_and_abort`). No other module ends or overwrites an open merge, and the text for a decision model never asks for `git merge --abort`. A new path that publishes, merges or starts new work in a worktree of a flow calls `settle_worktree` or `settle_epic` first.
- In `autopilot_driver/`, read the limit of active stories only through `flows.max_active` (its reader is `timing.max_active`). Never compare with the default constant of `timing`: the config of the user or of the repository can change the limit.
- In `autopilot_driver/`, the claim label `driver` (`conductrec.LABEL`) belongs to the conductor (`AP flow conduct`). A new path of `flow next`, `flow recover` or the watchdog that reads a lapsed claim or an unwatched session checks `conductrec` first: the watchdog restarts a lost conductor (`conductwatch`), and no chat starts a worker for it.
- In `autopilot_driver/`, a watchdog job of the CLI keeps `version` at `watchdogjob.LEGACY_VERSION`; the CLI version is `cli`. No other code compares a CLI version with a version of the old plugin line.
- In `autopilot_driver/`, filter the paths of each new file move or commit with `worktree.without_runner`. Commit only your own paths (`worktree.staged_paths`).
- In `autopilot_driver/`, a restart path makes no commit and no fetch, pull, rebase or merge of the base: the ralphex session resume needs the same inputs (see "The Session Resume" in `plugin/skills/autopilot/references/limits.md`). Two exceptions. (1) A batch of change requests (`changerun`) commits the plan path only, after a stop after a task. It makes no fetch, pull, rebase or merge. (2) The epic gate (`epicsync`) fetches the base, merges it into `epic/<slug>` with a normal merge commit and pushes it, also after a restart of the conductor. The gate starts it only when each story ended. While stories are left, `conductepic.base_cycle` only goes on with an open cycle `merge-conflict` of the epic, and it can call `epicsync` too. This changes the epic worktree and `epic/<slug>` only, never a story worktree, so no session resume needs the old inputs. It makes no rebase, no force push and no write to the base branch.
- In `autopilot_driver/`, a new publish path reads the recorded request first and uses the common rule. It opens a request through `prhost.open_pr`, which records it in `requests` of `flow.json`. The journaled publish (`publish.push_run`) calls `prhost.existing_pr`, `create_pr` and `remember` itself. A publish of a fix model follows the conductor rules (`hostenv.DECISION_ENV`). A conductor path gives the pushed commit, so a closed request, or a merged one without the commit, is not opened again (`prhost.existing_pr`). It runs each try through `publishretry.attempt` with a stable cause, and `Try again` calls `retry.renew` before the question clears. A new path that publishes the epic looks for files that are not committed first (`epicdirty.look`).
- In `autopilot_driver/`, each flow has one final request. A new path that can create it runs its lookup and create inside `prhost.final_request`, gives `watch` to `open_pr` or `create_pr`, reads the request with `final` (`prhost.existing_pr`), and takes this guard before `git_lock`. A closed or merged one blocks a new request, also by hand. The journal `final-request` keeps only a `pr-create` child that can still run: `flow stop` and `flow pause` wait for it (`flowcmd.orphan_children`), and `flow recover` gives no item for it.
- In `autopilot_driver/`, a takeover (`flow rebuild`) moves an epic to a new flow and holds `git_lock` of the old one. So a new path that writes a branch, a request or the state of an epic flow reads `steps.owner_problem` while it holds `git_lock`. The lock order is the operation lock of a journal, then `git_lock`, then `publish_lock`, and none of them is reentrant.
- In `autopilot_driver/`, the driver declares the success of a flow with a final request only with a proof of that request (`prhost.proof`: open or merged, into the recorded base, with the checked head and each story merge). A new path that records the request saves an empty `proof` in the same write (`epic.proof`, `publish.proof`), then reads the request and saves the proof. A new path that ends a flow as a success reads the saved proof first (`flowdone.epic_proved`, `publish_done`). A failed read and an old head wait (`prhost.temporary`), and each other result is a problem for the owner.
- In `autopilot_driver/`, each new publish write in the epic worktree goes into `epic.writes` of `flow.json` before the first change of a file (`publishwrites.record`, or `publishwrites.land` for the backlog items). `publishwrites.clear` removes the record after the commit. The driver restores nothing with no record, so a kill there leaves files that hold the epic gate.
- In `autopilot_driver/`, each new conductor path that syncs the base into the epic branch or publishes the epic reads `mergedrequest.look` first, through `mergedrequest.take`, when each story ended. A merged final request gets no base merge and no new request: a complete one ends the flow, and one with a missing part gets one problem (`mergedrequest.report`). After a failed read, the path writes nothing on the host or the epic branch. The manual `design publish` does not use this read.
- In `autopilot_driver/`, a story merges only with a proof for the exact commit that it merges (`conductend.proof_of`). One of these is the proof: the CI record of this commit and request permits the merge (`conductci.merge_ci`, `ciwait.MERGEABLE`), the epic on the host has the commit, the remote has no host, or a kill stopped this merge. With no proof, the story goes back to the stage `ci` (`conductend.recheck`): a new path never calls `design merge` past `merge_now` or the last look. A failed read is never "no checks": a missing `gh` or `glab`, no request, a host with no support, rules that nobody can read and another head give no proof. What the host does not say counts as required. A result `none` needs rules that require no check, and after a conflict a merge state that is known (`cihost.merge_state`). The decision model of `merge-conflict` only publishes the resolution: the conductor waits for its checks and merges it.
- In `autopilot_driver/`, each CI wait (a story, the check of a fix and the final request) reads the host through `cicommit.look`, which keeps one CI record for each commit (`commits` of `conductor.json`). The start of `ci_wait` and the runner tries never start again for a commit: only `Try again` of the user (`cicommit.reset`) and a requeue (`flowreopen`) reset them, never a timer. Send a cancel or a restart of a CI job through `cicommit` only: it saves an intent first, so a kill sends nothing twice. Read a host through `cihost`, and give a new check state or a new host its row in "The CI Wait" of `driver.md`.
- In `autopilot_driver/`, `design merge` reads the readiness of a stopped story from `published_ready` of the story record (`epicmerge.require_ready`), never from the draft state of the request: a host with no drafts, or a reused request, can show a ready request for a run that is not ready.
- In `autopilot_driver/`, each new `git log`, `git reflog show` or `git show` of a commit that the driver parses passes `--no-show-signature`: with `log.showSignature`, Git prints signature lines in the output. `git show <ref>:<path>` prints a file and needs no option.
- In `autopilot_driver/`, a story with no proof for its merge asks no question. The driver writes a problem of the class `ci` with the action of the owner, sets the step `blocked` with the commit in `no_proof` and leaves the request open (`conductend.no_proof`). The other stories go on. `conductend.last_look` reads each such commit one more time before the epic gate, and it saves the result, then the mark, then it merges.
- In `autopilot_driver/`, the conductor makes an epic `complete` only through its gate (`conductepic`): `epicready.read` must say `ready` (no conflict, and the CI record of the head of `epic/<slug>` permits the merge; a missing `gh` or `glab` never does). Then the gate closes the flow with `flowend.close`. One other way: a complete merged final request (`mergedrequest.accept`: a `merged` verdict of the CI record of the merged head), then the proof in `conductepic.ready`. While a problem of the flow is open, such as a blocked story, the same close gives `incomplete` and a draft. The conductor passes `close=False` to `steps.publish_epic`; only the manual `design publish` closes the flow itself, with `flowdone.close_epic`. The gate merges the base into `epic/<slug>` and pushes it (`epicsync`): never a rebase, a force push, a write to the base branch or a merge of the final request. The epic is the virtual story `epicstory.EPIC_ID` of `conductor.json`, with no entry in `steps`: a new conductor path that reads `steps` leaves it out. A conflict or failed checks of the final request are work for the fix cycle, not a question: the user is asked only when the attempts are used or only the user can act.
- In `autopilot_driver/`, each end that the conductor makes goes through `flowend`, and the open problems alone give the `result` of `flow.json` (`flowdone.close`) and the draft state of the final request. A new end path calls `flowend.close`, or `flowend.settle` before `flowdone.close`. An end that nobody can go on with (`conductgiveup.end`) opens the request from the pushed commits only, and only when a story is merged: no commit, no push and no base merge. A stop answer of the user and `flow stop` open no request. Only `finalpr` writes the marked part of the request, and it changes no request that a person marked ready, merged or closed. The driver never merges the final request, and it does nothing with it after the end of the flow: no watch, no commit status and no hold branch.
- In `autopilot_driver/`, a flow whose conductor the watchdog gave up (`refused` of `conductor.json`) ends through `endpass` only. The end pass runs no stage, and its last try calls no host. An end blocks the open stories through `flowdone.block_open` only: under the flow lock, it asks again if the end is still wanted, because a requeue or `AP flow conduct` can come first. A new command that shows a flow calls `endpass.look` first.
- In `autopilot_driver/`, the text of a request holds no local path. `finalpr.private` writes `<local path>` in place of each absolute path of this computer. A new problem text in a request goes through it, or holds fixed words and numbers only. The problem of a dirty epic worktree gives the number of files and no file name. A new kind of folder of a flow goes into `finalpr.local_roots`, which also finds a path with a space. The local record and the report keep the full values. An action has one limit in each place, `retry.ACTION_CHARS`: with two limits, each end pass writes the problem again.
- In `autopilot_driver/`, the report reads saved records only, never the host. A new report fact goes into `reportfacts`, `termreport`, the field table of `report.md` and the `report` row of `driver.md`. A new check state also goes into `reportfacts.CHECK_STATES` and `termreport.CHECKS`.
- In `autopilot_driver/`, a stop answer of the user wins over a lost conductor, and over each other end of a part that the conductor gave up. A new end path reads `endpass.stop_answer` before it writes on the host and before it closes the flow. After a stop answer, it writes nothing on the host. `endpass` has no `Conductor`, so it stops the flow with `AP flow stop` in a subprocess (`stop_on_answer`). A timer answer and a recommended answer do not count (`conductrec.user_stops`).
- In `autopilot_driver/`, a batch of change requests owns its story ("Change Requests" in `driver.md`). A new conductor path that acts on a story in the stage `plan` or `run` checks `changeapply.owns` first.
- In `autopilot_driver/`, a story of `steps` with no `plan_session` is rebuilt (`flow rebuild`): no plan stage proved its plan, so `start_run` checks it (`rebuilt_run`) before a run. A new path that starts the run of a story keeps this check.
- In `autopilot_driver/`, a SIMPLE flow on the conductor is the one virtual story `simplestory.SIMPLE_ID` (`simple`) of `conductor.json`, with no entry in the `steps` of `flow.json`. A new conductor path that reads `steps` handles it: use `simplestory.step_of`, `worktree_of`, `story_ids` and `of_story` ("The SIMPLE Stages" in `driver.md`).
- In `autopilot_driver/`, the side record `side.json` (`side`, "Side Work" in `driver.md`) holds ids, fixed words, numbers, hashes and paths: no brief and no result text (they stay in `side/<id>/`, and only `side show` prints a cut of the result). `side done` keeps a side worktree. Only `cleanup.remove_side` removes it, after the checks of `folder_blockers` and `sideplace.unique_commits`, and it never removes the folder of a `--dir` task. A view of a side task (status, `flow next`, report, recover) shows ids and fixed text only, and its route holds fixed words only (`host`, `model`, `effort`, `source`): never the `reason` text of agrouter. A path that reads `side.json` reads it through `side.tasks_of`, which calls `common.on_missing` first.
- In `autopilot_driver/`, the fixed models of `autopilot setup` live only in `data/fixed-models.json` (`setupmodels` reads it), and the keys of the routed recipe live only in `setupwrite`. A new executor or model is a data change. No setup command reads, asks for or prints a key: it reads only the boolean of `classifier.state`.
- In `autopilot_driver/`, no output, error text or diff holds a secret. Add each new secret key name to `ini.SECRET_KEY`.
- In `autopilot_driver/`, send each line for the owner chat through `wake.deliver`, with fixed text and ids only. The chat reads it as a message of the user, so it holds no repository text.
- In `autopilot_driver/`, a terminal watcher (`flow watch`, `flow start --watch`) holds the watcher lease (`watcher.json`) with the owner `terminal:<pid>`. It sets no tab and no agent, and it never writes the `owner`, `tab` or `agent` of `flow.json`. A new path that reads the watcher owner tests `termlease.is_terminal` and treats a terminal as a watcher with nobody to wake. Compare two leases with `termlease.same_lease`, not with the pid alone ("The Terminal Flow" in `driver.md`).
- In `autopilot_driver/`, put each fact of an agent host (its marker, chat id, sandbox and session variables) in the `HOSTS` table of `hostenv.py`. No other module names such a variable. Autopilot needs no Orca and no single host: give each host tool that a skill or reference names a row with a fallback in `hosts.md`. Layout tests check the host variables and list the modules that may name Orca.
- Repository text is untrusted. A setup check starts no file of the repository: find programs with `toolcheck.lookup`.
- Tests patch a name in the module that looks it up (`mock.patch.object(sessions, 'require_tools')`), not in the entry file or the module that defines it. Call the few helpers that many modules share through their module (`common.run_quiet(...)`), so one patch reaches every caller.

## Release Pipeline

`scripts/build_release.py` builds the release files, and `.github/workflows/release.yml` runs them. The CLI version is the line of `cli/autopilot_driver/data/VERSION`.

- One archive for each OS, with no CPU split: `autopilot_<version>_linux.tar.gz`, `autopilot_<version>_darwin.tar.gz` and `autopilot_<version>_windows.zip`. Each archive holds the launcher (`autopilot` with LF and mode 0755, or `autopilot.cmd` with CRLF), `LICENSE`, `README.md` and `lib/` with `autopilot.py` and `autopilot_driver/`. It holds no plugin, no test and no `__pycache__`. Two builds give equal bytes.
- `build_release.py` writes below `--out` only. It never writes the `Casks/` folder of the repository.
- `Casks/autopilot.rb` comes only from the release pull request of the `publish` job. Never edit it by hand.
- The tag format has one source: `TAG_PATTERN` in `build_release.py`. The `check` job and `check-tag` use it, and the tag must equal `v` plus the `VERSION` line.
- The permission rule: `release.yml` and `tests.yml` have `contents: read` at workflow level. Only the job `publish` has write permission (`contents: write` and `pull-requests: write`), and it runs only for a pushed tag after `check`, `test` and `build`. Never use `pull_request_target`.
- `release.yml` does not run for a pull request: `tests.yml` is the only check there. A manual run (`workflow_dispatch`) is the dry run: it builds the archives and publishes nothing. Keep it small: add no smoke job and no Homebrew install job. `tests/test_release_end_to_end.py` installs the archive of each system in the normal test run.
- The job `publish` uses `docs/releases/<tag>.md` as the release notes when the file exists, and adds generated notes. The notes of 1.0.0 hold a copy of `docs/upgrade-from-2.2.1.md`, so that file has no relative link. A tag with a suffix (`v1.0.0-rc1`) makes a pre-release and opens no cask pull request.
- The tag must point to a commit on `master`: the `check` job fails otherwise. A tag run also runs the full test suite on Ubuntu before `publish`.
- The job `publish` checks that the remote tag still points to the tested commit, and a retry resumes from the release and the cask branch that exist. `build` refuses an `--out` folder that reaches `Casks/`.
- Owner steps: see "Release Steps of the Owner" below. A pull request that `GITHUB_TOKEN` opens does not start CI, so the owner starts it by hand.
- No story and no agent pushes a tag or makes a release.

### Release Steps of the Owner

The owner does these steps in this order. No story and no agent does them.

The first release (CLI 1.0.0 and plugin 2.3.0):

1. Settings, Actions, General: allow GitHub Actions to create pull requests. The job `publish` needs this to open the cask pull request.
2. Settings, Rules: add a tag ruleset for `v*` with the rules "restrict updates" and "restrict deletions".
3. Merge the story pull requests, so that `master` holds `data/VERSION` 1.0.0, the plugin 2.3.0, `docs/releases/v1.0.0.md` and `docs/upgrade-from-2.2.1.md`. CI must pass on `master`.
4. Run `python3 scripts/build_release.py check-tag v1.0.0` in a clean checkout of `master`. It must pass.
5. Push the tag from the head of `master`: `git tag v1.0.0` and `git push origin v1.0.0`. Never move or delete a pushed tag.
6. Wait for the jobs `check`, `test`, `build` and `publish`. A failed job can run again: `publish` resumes from the release and the branch that exist.
7. Find the release `v1.0.0`: three archives, `checksums.txt` and the notes of `docs/releases/v1.0.0.md` with the generated notes.
8. The job `publish` opens the pull request `homebrew-1.0.0` with `Casks/autopilot.rb`. Start its CI by hand (close and reopen the pull request), then merge it. Never edit the cask by hand.
9. Open the pull request of `svtlv/cc-stuff` with the two entries of `docs/releases/v1.0.0.md` (the Claude entry and the Codex entry, with no `ref`, `version` or `sha`). In the same pull request, remove the old local `./autopilot` entries and the Autopilot files of `cc-stuff`. Merge it.
10. Run `claude plugin install autopilot@svtlv-cc-stuff` and `codex plugin add autopilot@svtlv-cc-stuff` by hand once, and record the result.

A later CLI release:

1. Set the new version in `cli/autopilot_driver/data/VERSION`: a patch for a fix, a minor for a new command or option, a major for a removed or changed command, option or output field that a released plugin uses.
2. Write `docs/releases/<tag>.md` with the changes that matter to a user. The workflow adds generated notes.
3. A new major version also needs a new range in `plugin/scripts/cli-versions.json`, with `tests/test_plugin_find_cli.py`, and a new plugin release.
4. Merge to `master` with CI green. Then do steps 4 to 8 of the first release with the new tag (`v` plus the `VERSION` line). A tag with a suffix (`v1.1.0-rc1`) makes a pre-release and opens no cask pull request.
5. The marketplaces follow `master`, so a CLI release needs no change in `cc-stuff`.

A later plugin release:

1. Raise the plugin version in `plugin/.claude-plugin/plugin.json`, in `plugin/.codex-plugin/plugin.json`, in `metadata.version` of each `SKILL.md` and in the table of `README.md`. A pull request that changes `plugin/` always raises it: Claude Code reads only a new version. `scripts/validate_plugins.py` checks that the two manifests agree. Check the skills and the table by hand.
2. Merge to `master`. This is the release: it has no tag and no change in `cc-stuff`, and a marketplace entry never holds a `version`, `sha` or `ref`.
3. A change of the plugin that needs a new CLI command merges only after that CLI release. The same pull request raises the minimum in `plugin/scripts/cli-versions.json`.

### Install Scripts

`scripts/install.sh` (Linux and macOS) and `scripts/install-windows.ps1` install the release archive of the current OS. Both need no root, check Python 3.9+ first, check the SHA-256 against `checksums.txt`, run the staged launcher with `--version` and only then change the install.

- POSIX: the full archive tree goes to `<data>/<version>/`, and `<bin>/autopilot` is a symbolic link to the launcher there. Old version folders stay, because a running conductor or watchdog job holds the path of its entry file.
- Windows: the archive tree goes to one folder (`autopilot.cmd` and `lib\` side by side), and that folder joins the user `PATH`.
- Variables: `AUTOPILOT_VERSION` (a pinned tag; the latest release when unset) and `AUTOPILOT_RELEASE_DIR` (a local folder with the archive and `checksums.txt`; it needs `AUTOPILOT_VERSION`) in both scripts. `AUTOPILOT_BIN_DIR` (the folder of the link, default `~/.local/bin`) and `AUTOPILOT_DATA_DIR` (default `${XDG_DATA_HOME:-~/.local/share}/autopilot`) on POSIX only. `AUTOPILOT_INSTALL_DIR` (the whole install folder, default `%LOCALAPPDATA%\Programs\autopilot`) and `AUTOPILOT_NO_PATH_UPDATE=1` on Windows only. `AUTOPILOT_INSTALL_TEST_FAIL=1` (Windows script only, for tests) forces a failure after the copy of `lib\`, to test the rollback; a real install never sets it. The two folder variables have different names on purpose: one name for a link folder and for a whole install folder would be a trap.
- Each script holds a copy of `TAG_PATTERN`. `tests/test_install_scripts.py` runs one table of tags through the scripts and through `TAG_PATTERN`, and both must agree.
- An upgrade to a new version never touches the old version folder, so a running flow keeps its entry file. A reinstall of the same version moves the folder for a short moment: do not do it while a flow runs.
- A test or a shell command that runs a script uses the full isolation set of `build_release.smoke_env(work)` (both scripts run the driver with `--version`), plus its own `AUTOPILOT_BIN_DIR`, `AUTOPILOT_INSTALL_DIR` and `AUTOPILOT_DATA_DIR` below the same temp folder, `LOCALAPPDATA`, and `AUTOPILOT_NO_PATH_UPDATE=1`. Never run a script with the real home.

## Autopilot Test Isolation

- A test that starts a real supervisor or a real conductor (`AP flow conduct`, `conductlaunch.start`) sets `AUTOPILOT_LAUNCH_METHOD=popen`. This test-only hook forces the plain start, so no test calls a real `launchctl` or `systemd-run`. A test that kills such a process keeps its `Popen` handle and waits for it: an unreaped process still looks alive to a pid check, so the watchdog never restarts it.
- The driver always runs the steps of a flow, so `flow start --kind`, `flow start --watch --plan` and `flow kind` start a real conductor. `design step --state queued` of a flow with a `conductor.json` can start one too, and it reads a recorded final request: fake `conductlaunch.start` and the host. A terminal watcher (`termwatch.Watcher`) does too, when the triage question has an answer. An in-process test fakes `conductlaunch.start`. A subprocess test that needs no conductor starts the flow with no kind (`flow start --task`). If it needs a kind, it writes the kind with `autopilot_ready.record_kind`.
- A test uses its own temporary state folder. It never sets, changes or deletes the live `AUTOPILOT_STATE_DIR` or `~/.local/state/autopilot`.
- A test changes a limit with `autopilot_fence.limits(case, ...)`. A decision retry waits `decision_retry_delay` (5 minutes), and a new read of a lost decision record waits `record_retry_delay` (5 minutes). A test that needs the retry at once sets the key to `0s`.
- A test never reads the real home folder, `~/.claude.json` or a login. `tests/temp_home.py` gives the test process and its children a temporary `HOME`, and removes `CLAUDE_CONFIG_DIR` and `AUTOPILOT_SESSION`. It also sets `USERPROFILE`, `AGROUTER_CONFIG_DIR`, `RALPHEX_CONFIG_DIR`, `AUTOPILOT_CONFIG` and `CODEX_HOME` to folders of that temporary home. Import it before the driver. `tests/autopilot_fence.py` imports it, so each autopilot test module has the six variables, also when it runs alone. Add the import to a test file that has no fence and starts a host CLI.
- `scripts/trace_home_reads.py` runs `scripts/run_tests.py` (default `--all`) under an audit hook. It exits 1 when a test or a child process opens a file below the real home. The trace is not part of the unit run and not part of CI. Run it after a change of a config reader or of the fence. It cannot see a child that runs with `-I`, `-S` or `-E`, a clean `env` or its own `PYTHONPATH`.
- The driver mirrors its state into `<git common dir>/autopilot-mirror/`. The test-only variable `AUTOPILOT_MIRROR_FENCE` limits the mirror to the Git folders below its folder.
- Each autopilot test module imports `tests/autopilot_fence.py`. It sets the fence to a new empty folder, so the mirror is off. Only the mirror and kill tests set the fence to the temporary folder that holds their own repository.
- A shell command or smoke test that runs the driver sets `AUTOPILOT_MIRROR_FENCE` to its own temporary folder in the same call. A temporary state folder alone does not protect the real mirror.
- `tests/autopilot_fence.py` also sets the test-only variable `AUTOPILOT_WATCHDOG=off`, so no test starts a watchdog or touches a real user job. Only a test with a fake job manager, a temporary home folder and a temporary state folder may patch `watchdogjob.auto_start_allowed`. A shell command or smoke test that runs the driver sets `AUTOPILOT_WATCHDOG=off` too.
- `tests/autopilot_fence.py` also sets the test-only variable `AUTOPILOT_NET_CHECK=on`: the network check passes and opens no connection. A test of a lost network patches the check or sets `off`. A shell command or smoke test that runs the driver sets `AUTOPILOT_NET_CHECK=on` too.
- `tests/autopilot_fence.py` also sets the test-only variable `AUTOPILOT_DESIGN=1`: the runner has the design step, so no fake runner refuses an epic. A test of the version check or of an old runner removes it (`mock.patch.dict`). A shell command or smoke test that runs the driver with a fake old runner unsets it.
- `tests/autopilot_fence.py` also sets the test-only variable `AUTOPILOT_END_STAGES=off`: the conductor runs no publish, CI wait or merge for a state root in a temp folder. A test of the end stages removes it (`mock.patch.dict`). A shell command or smoke test that runs `AP flow conduct` sets `AUTOPILOT_END_STAGES=off` too, unless it has its own bare remote and a fake `gh`.
- `tests/autopilot_fence.py` also removes each `ORCA_*` variable and the `orca` command of the `PATH`, so no test sends a line to the real chat. Only a test of the Orca targets adds a fake `orca`. A shell command or smoke test that runs the driver unsets `ORCA_AGENT_SESSION_ID`, `ORCA_CLI_COMMAND` and `ORCA_TERMINAL_HANDLE`, and sets `AUTOPILOT_WAKE=off`.
- `tests/autopilot_fence.py` also sets the test-only variable `AUTOPILOT_WAKE=off`: no test types a line into a tab, calls `orca agent send` or shows a notice. A test of a line mocks `wake.deliver` and sets `AUTOPILOT_WAKE=type` itself.
- A test never replaces `time.sleep` itself: the wait for a subprocess calls it too. Use `own_sleep` of `tests/test_autopilot_guard.py`, which replaces it in one module.
- The driver refuses new work while a required setup item is open. A test that runs `flow start`, `plan`, `plan-review` or `run` as new work uses `tests/autopilot_ready.py`.
- A test that keeps the real `PATH` sets `autopilot_ready.NO_SANDBOX_CHECK`, so no real `codex sandbox` starts.
- A test or smoke command sets `HOME`, `USERPROFILE`, `CODEX_HOME`, `AGROUTER_CONFIG_DIR`, `RALPHEX_CONFIG_DIR` and `AUTOPILOT_CONFIG` to temporary paths.
- Never run `setup-check --routing` or `notifications --test` with real configs. The first costs money. The second sends a message.
- Never run `probe account-resume` with real profiles. It costs money and writes session files into both profiles. Test it with fake CLIs.
- A test of the decision model (`decide.py`) uses a fake `claude` or `codex` on `PATH`, `AUTOPILOT_LAUNCH_METHOD=popen` and its own state folder. No real model starts.

## Running the Tests

```bash
python3 scripts/run_tests.py                # the unit run: every file not in INTEGRATION
python3 scripts/run_tests.py --integration  # only the INTEGRATION files
python3 scripts/run_tests.py --all          # every file: the CI command
python3 scripts/run_tests.py --by-class     # each test class in its own process (any set)
python3 scripts/trace_home_reads.py         # --all under a trace: exit 1 on a read below the real home
python3 -m unittest discover -s tests       # every test, one after the other
```

- `scripts/run_tests.py` runs each `tests/test_*.py` in its own process with its own temporary folder. By default, at most 4 run at a time (`--jobs N`). It prints the full log of each file that fails. The totals line names the set that ran: `unit`, `integration` or `all`.
- `INTEGRATION` in `scripts/run_tests.py` lists the slow test files, each with its reason: the tests start real processes (a supervisor, a runner, a fake CLI) and wait for them, kill or restart them, run end to end, or make many real Git repositories. A new test file that starts real processes goes into `INTEGRATION` with its reason. Do not split a file between the sets.
- `.github/workflows/tests.yml` runs `--all` on Ubuntu, macOS and Windows, on each push to master and each pull request (also into `epic/*`). Each system has one job. If Windows takes more than 15 minutes, remove slow tests first. `--shard K/N` runs every Nth test of each file, so several machines can share the tests.
- After each task and before its commit, run only the test files of the changed modules (`python3 -m unittest tests.test_<module>`). Also run an integration file when it tests the changed code and it is the only one that does. Run the unit run (`python3 scripts/run_tests.py`) once, in the last verify step of a plan or before a pull request. Do not run `--all` or `--integration` locally unless the user asks. The full suite runs in CI on the pull request, and a story merges only when CI passes.
- Keep the suite small: the tests cover about 90% of the autopilot code. Add a test for a new behavior or a fixed bug, not for each wording or each value of the same branch. Always keep a test of a kill and its recovery, a lock, a publish, a merge and a secret.
- `SPLIT` in `scripts/run_tests.py` names a file whose tests take much longer than those of the other files, and the number of processes that share them. A long kill matrix uses `@in_parts(N)` of `tests/test_autopilot_kill.py`, so N tests share its crash points.
- `CLAUDE.md` includes this file, and `.ralphex/config` and the Codex wrapper pass it as a doc. To add or rename a project document, run the `set-docs` command of `cli/autopilot.py` and list every document (see `python3 cli/autopilot.py set-docs -h`). It changes both lists together: never edit the `claude_args` list or the wrapper `docs` array by hand.
- The test files run at the same time. So a test shares no file, process name or other resource with another test file, and it passes when its file or its class runs alone.
- Put a test class that fails only under load in `ALONE` of `scripts/run_tests.py`, with the reason in a comment. Do not skip the test, and do not raise a time limit in it.

## Testing a Plugin Locally

```bash
claude --plugin-dir ./plugin
claude plugin validate ./plugin
python3 scripts/validate_plugins.py
python3 scripts/run_tests.py   # the unit run; --all is the CI command
```

In a checkout, the plugin reads no file of `cli/`. It calls the installed `autopilot` command, which `plugin/scripts/find_cli.py` finds, so install the CLI first. A marketplace install takes only `plugin/` and needs the same CLI. Verify skills load by asking questions that match their trigger phrases, or running `/autopilot:<skill>` in Claude Code or `$<skill>` in Codex. For host format references, see [Claude manifests](https://code.claude.com/docs/en/plugins-reference) and [Codex packaging](https://developers.openai.com/plugins/build/plugins).

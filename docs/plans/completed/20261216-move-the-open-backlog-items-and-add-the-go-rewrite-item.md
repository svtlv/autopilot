# Story 3: Move the open backlog items and add the Go rewrite item

## Overview

Copy the open Autopilot backlog items of `cc-stuff` (read from commit 05cea83 with `git show`, never from the working tree) into `docs/backlog/`. Correct each `where:` path and each link. Add the quota follow-up links, add the Go rewrite item, and rebuild the index `docs/backlog/README.md` in the order of the source. Do not start the Go rewrite.

The set of items:

| Group | Count |
|---|---|
| Files with `autopilot` in the name | 66 |
| Less the extract item (this epic) | -1 |
| Less the five items that stories 4, 5, 6 and 8 fix: `remove-the-worker-path-code`, `older-tests-read-user-configs`, `lock-stale-hook-names`, `recover-lost-conductor`, `session-start-hook` | -5 |
| Plus `20261209-run-tests-files-that-read-a-changed-file.md` | +1 |
| Plus `20261206-agrouter-prompt-free-quota-command.md` | +1 |
| Moved items | 62 |
| New: the Go rewrite item | +1 |
| Already here: `20261216-autopilot-tests-read-the-repository-config.md` | +1 |
| Items in `docs/backlog/` after the story | 64 |

Settled questions (recorded here; the epic text stays as it is):

- Question 3 (where do links to completed plans and designs point): to GitHub URLs pinned to 05cea83, in the form `https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/<path>`. The path is the real path at that commit (a plan that sits in `docs/plans/` in the text is in `docs/plans/completed/` there). The same rule covers an item that stays in `cc-stuff`.
- The search of the other items of `cc-stuff/docs/backlog/` (the 6 files without `autopilot` in the name) gives this result. The count stays 62.

| Item | Decision | Why |
|---|---|---|
| `20261209-run-tests-files-that-read-a-changed-file.md` | Moves (in the 61) | It names `scripts/run_tests.py` and the rules of `AGENTS.md`. |
| `20261206-agrouter-prompt-free-quota-command.md` | Moves | The Autopilot part is the `quota.py` step and `limits.md`. |
| `20261201-partner-background-mode.md` | Stays in `cc-stuff` | The work is in the `partner-agents` plugin. Autopilot is only the user of it. |
| `20261206-agrouter-installer-get-filehash.md` | Stays | The fix is in the agrouter repository ("not here"). |
| `20261206-agrouter-refuse-repository-classifier-key.md` | Stays | The work is an agrouter guard. The one Autopilot line (the docs name the guard) follows that fix. |

- The two Agrouter items that stay name `autopilot/skills/...` paths. They are not moved, so they need no path change.

How a link changes (each target is one of four kinds):

| Target of the link | New link |
|---|---|
| An item that moves (including the quota item and the Go item) | Relative link, `20261206-...md` |
| The extract item (this epic) | Relative link to `../designs/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md` |
| An item that stays in `cc-stuff` or that a later story fixes (the five, `partner-background-mode`, the two Agrouter items) | GitHub URL pinned to 05cea83, path `docs/backlog/<name>` |
| A completed design or plan | GitHub URL pinned to 05cea83, at the real path |

Rules for every task:
- A test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Side findings: fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/` (format in `docs/backlog/README.md`) and do not fix it.
- Read the source only with `git -C /Users/svtlv/Projects/cc-stuff show 05cea83:docs/backlog/<file>`. Never write in that repository.

## Context

- Files involved: `docs/backlog/*.md` (new), `docs/backlog/README.md` (rebuilt), `tests/test_backlog_items.py` (new), `tests/test_autopilot_import.py` (one table line), the epic `docs/designs/completed/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md` (read only).
- Related patterns:
  - The item format is in `plugin/skills/autopilot/references/backlog.md`. The driver reads the front matter and the README headings (`cli/autopilot_driver/backlog.py`, `layout.py`: `BACKLOG_HEADINGS`).
  - Keep the three README headings of the driver, so `AP backlog add` keeps working. Use the numbered list `N. [title](file) (P#).` of the present README.
  - `tests/test_autopilot_release.py` already checks that each item has a README line and that each README link exists.
  - `tests/test_autopilot_import.py` scans `cli`, `plugin`, `tests`, `scripts` and the root files for the old repository name. It does not scan `docs/`. The new test builds the name as `'cc' + '-stuff'`.
- Path map for `where:` and for text (paths of the source on the left, new layout on the right):

| Source | New |
|---|---|
| `autopilot/skills/autopilot/scripts/autopilot_driver/` | `cli/autopilot_driver/` |
| `autopilot/scripts/autopilot.py`, `skills/autopilot/scripts/autopilot.py` | `cli/autopilot.py` |
| `autopilot/skills/...`, `autopilot/hooks/...` | `plugin/skills/...`, `plugin/hooks/...` |
| `tests/...`, `scripts/run_tests.py` | Same path |

Line numbers stay: the imported code is the same commit.
- Dependencies: the Agrouter repository `svtlv/agrouter` (public, default branch `master`). Its item `docs/backlog/claude-usage-probe-not-reported-on-some-plans.md` exists on `origin/master`. The item for the `agrouter quota` command does not exist there yet.

## Development Approach

- **Testing approach**: Regular. Task 1 writes the test file and the copy together. Each later task adds its checks.
- Complete each task fully before the next one.
- Make the mechanical edits with one throwaway Python script that lives in a folder from `mktemp -d`, outside the repository. Do not commit it. Review `git diff --stat` and read the changed lines of each rule.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**
- After each task run only the files of the changed modules (`python3 -m unittest tests.test_backlog_items tests.test_autopilot_release tests.test_autopilot_import`). Run the unit run (`python3 scripts/run_tests.py`) once, in Task 5. Do not run `--all`.
- The new test never depends on the number of items, because later stories remove items with `git rm`.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.
- A shell command that runs the driver sets `AUTOPILOT_MIRROR_FENCE`, `AUTOPILOT_WATCHDOG=off`, `AUTOPILOT_WAKE=off` and `AUTOPILOT_STATE_DIR` to its own temporary values in the same call. This story needs no such command.

## Implementation Steps

### Task 1: Copy the 61 items and rewrite paths and links

**Files:**
- Create: 61 files in `docs/backlog/` (all moved items except the quota item)
- Create: `tests/test_backlog_items.py`
- Modify: `tests/test_autopilot_import.py` (one line in `OUTSIDE_READS`: the new test reads `docs/backlog/*.md`)

- [x] build the list: `git -C /Users/svtlv/Projects/cc-stuff ls-tree --name-only 05cea83 docs/backlog/`; keep the files with `autopilot` in the name, remove the extract item and the five fixed items, add `20261209-run-tests-files-that-read-a-changed-file.md`; check that the list has 61 names (the quota item is Task 2)
- [x] in a script outside the repository, write each file from `git show 05cea83:docs/backlog/<name>` with these changes: (a) the path map above, in `where:` and in the text; (b) each link and each bare mention of a backlog file or of `docs/designs/...` or `docs/plans/...` becomes a link by the four-kind table; resolve the real path of a design or plan with `git ls-tree` at 05cea83; (c) a path in a code span that becomes a link keeps its text
- [x] a `where:` that names a completed design or plan of `cc-stuff` (for example `docs/designs/completed/20261206-autopilot-limit-recovery.md:280` in `20261206-autopilot-multi-project-account-limits.md`) does not exist here. Rule: write it as the GitHub URL pinned to 05cea83 at the real path, with `:280` changed to `#L280`. The test skips a `where:` that starts with `https://`. Do not drop the `where:` and do not skip `docs/` paths
- [x] a plan or design that the text names with the path `docs/plans/<name>` can sit in `docs/plans/completed/` at 05cea83 (for example `docs/plans/20261201-autopilot-2-orchestrator.md`, the story 3 and story 15 plans, and the relative link to the story 11 plan). Always take the real path from `git ls-tree` at 05cea83, never the written path
- [x] leave `docs/designs/20261104-multi-user-digest.md` (it is a design of another repository, not in `cc-stuff` at 05cea83) as a code span with no link
- [x] read `git diff --stat` and `grep` the result: no old path prefix without the `cli/` or `plugin/` prefix remains. The old prefixes are exactly `autopilot/skills`, `autopilot/hooks`, `autopilot/scripts`, `skills/autopilot/scripts` and `scripts/autopilot_driver`. Do not flag `.autopilot/config` or `~/.config/autopilot/config`
- [x] `grep` for `](../` links, but only for targets that start with `docs/`, `plans/` or `designs/` after the `../` steps: none remains in this form (each becomes a relative link to an item or a pinned URL). A link to code (for example `](../../autopilot/skills/autopilot/scripts/autopilot_driver/gate.py#L395)`, `conductprompt.py#L364` or `references/preflight.md#optional-items`) is not flagged: the path map turns it into a valid link such as `../../cli/autopilot_driver/gate.py#L395`. Check each code link by hand: it must resolve after the map. Fix by hand what the script missed
- [x] write `tests/test_backlog_items.py`. Start it like the other autopilot tests: set up `sys.path` for `cli/` the way `tests/test_autopilot_release.py` does, and write `import autopilot_fence` before `import autopilot_driver.backlog` (the fence imports `temp_home`). Add helpers that take a folder (so a test can use a temporary folder): `broken_links(folder)` (each relative markdown link, with `#fragment` removed, resolves), `old_paths(folder)` (a `where:` line or text with one of the five exact old prefixes above), `front_matter_errors(folder)`
- [x] tests on the real `docs/backlog`: each item has `worth` in `yes|later|no`, `priority` in `P1|P2|P3`, a unique `finding_key`, a title, and a `where:` path that exists (strip `:line`; skip a `where:` that starts with `https://`, holds several paths or is prose); `broken_links` is empty; `old_paths` is empty; `backlog.repo_items(ROOT)` of the driver returns each item; none of the extract item and the five fixed items is present; a pinned link holds `05cea83`
- [x] test of the pins: collect each `https://github.com/svtlv/cc-stuff/blob/05cea83.../<path>` URL of `docs/backlog/` (build the repository name as `'cc' + '-stuff'`) and check with `git -C <source repository> cat-file -e 05cea83:<path>` that the path exists. The test finds the source repository from the variable `BACKLOG_SOURCE_REPO` and skips when it is not set or the commit is missing (CI has no such repository). Run it once here with the variable set to `/Users/svtlv/Projects/cc-stuff`; the test only reads
- [x] tests of the helpers in a temporary folder: a broken link, an old path (but not `.autopilot/config`) and a missing `finding_key` are each found
- [x] run `python3 -m unittest tests.test_backlog_items tests.test_autopilot_import tests.test_autopilot_release` - must pass before task 2 (the release test needs a README line for each item, so a provisional index in file-name order stands in until Task 4 rebuilds it; the pin test ran with `BACKLOG_SOURCE_REPO` set: 56 pinned links, 13 paths)

### Task 2: The quota item and its Agrouter links

**Files:**
- Create: `docs/backlog/20261206-agrouter-prompt-free-quota-command.md`
- Modify: `tests/test_backlog_items.py`

- [x] copy the item from 05cea83 with the rewrites of Task 1
- [x] add `where: cli/autopilot_driver/quota.py` to the front matter
- [x] criterion 4 (the new step): paths become `cli/autopilot_driver/quota.py` and `plugin/skills/autopilot/references/limits.md`; "the epic" becomes a link to the completed design `20261206-autopilot-limit-recovery.md`, pinned to 05cea83; criterion 5 (the tests) stays
- [x] criteria 1 to 3 are Agrouter work: move them to a new section `## Dependency (svtlv/agrouter)` as plain bullets (no checkbox). The section says: the `agrouter quota` command is an item of `svtlv/agrouter` that does not exist yet; this item stays open here until that command ships; the new step needs only the command and the `readiness` object. Keep the open criteria here as the Autopilot work (the step and its tests)
- [x] link the Agrouter side as GitHub URLs: the folder `https://github.com/svtlv/agrouter/tree/master/docs/backlog` (the place of the new item) and `https://github.com/svtlv/agrouter/blob/master/docs/backlog/claude-usage-probe-not-reported-on-some-plans.md`; keep the relative link to `20261206-autopilot-multi-project-account-limits.md`
- [x] test: the quota item holds both Agrouter URLs, names `cli/autopilot_driver/quota.py` and `plugin/skills/autopilot/references/limits.md`, and its Dependency section has no `- [ ]`
- [x] run `python3 -m unittest tests.test_backlog_items tests.test_autopilot_release` - must pass before task 3 (also ran the import test and the pin test; the provisional README index got the quota line)

### Task 3: The Go rewrite item

**Files:**
- Create: `docs/backlog/20261216-autopilot-rewrite-in-go.md`
- Modify: `tests/test_backlog_items.py`

- [x] front matter: `worth: later`, `added: 2026-12-16`, `finding_key: autopilot-rewrite-in-go`, `priority: P3` (no `where`: it touches the whole tree)
- [x] Evidence: CLI 1.0.0 stays Python with the standard library (epic decision log); the sister repositories `svtlv/agrouter` and `svtlv/ralphex` are Go and release with GoReleaser; the epic notes this item back. Link the epic by relative link
- [x] acceptance criteria (none starts the work). They name the changes that the rewrite causes:
  - Archives: one archive for each OS and CPU (`linux`, `darwin`, `windows` with `amd64` and `arm64`) instead of one for each OS; a binary replaces the launcher, `autopilot.cmd` and `lib/`
  - Release: GoReleaser replaces `scripts/build_release.py` and the `gh` steps of `.github/workflows/release.yml`; the tag checks, the tests, `checksums.txt`, the notes and the cask pull request stay; the dry run and the permission test follow
  - Cask: one URL and checksum for each CPU; the Python formula dependency goes
  - `scripts/install.sh` and `scripts/install-windows.ps1`: pick the archive by CPU; no Python 3.9+ check; install one binary (`autopilot`, `autopilot.exe`) with no `lib/` folder; keep the tag check, the SHA-256 check and no root
  - Plugin and hooks: `hook.sh` looks for `autopilot.exe` and not `autopilot.cmd`; the range of accepted CLI versions stays the same data file
  - Upgrade: a Python install is replaced by the binary at the same path; the 2.2.1 fixture and the state files stay readable
  - Repository: `.python-version`, the `Python 3.9+` rule and the standard-library rule leave `AGENTS.md`; CI gets Go build and test jobs; the Python tests become Go tests or run as a conformance suite
- [x] Related work: the epic (relative link), and a note that story 11 and story 12 of the epic build the Python archives and scripts that this item replaces
- [x] test: the item exists, has `worth` and `priority` set, and names `GoReleaser`, `checksums.txt`, `install.sh` and `install-windows.ps1`
- [x] run `python3 -m unittest tests.test_backlog_items` - must pass before task 4 (a provisional index line for the Go item stands in until Task 4)

### Task 4: Rebuild the index

**Files:**
- Modify: `docs/backlog/README.md`
- Modify: `tests/test_backlog_items.py`

- [x] start from the intro text of the present README (it matches `BACKLOG_README` of the driver) and keep the three headings of the driver: `## Actionable (`worth: yes`)`, `## Later (`worth: later`)`, `## Not worth doing now (`worth: no`)`
- [x] the present README and the source README use a numbered list (`1. [title](file) (P#).`), and `tests/test_autopilot_release.py` requires numbers that count from 1 with no gap. Keep the numbered list: renumber all lines from 1 in the final order, and convert the existing `1.` line of the story 1 item into the same form at its place. Do not use bullets. Check that the release test passes
- [x] list each item as `N. [title](file) (P#).` (N counts from 1 with no gap, across the sections in the order of the file) in the order of the source README. Keep the one-line note of the source under an item (rewrite the links in it). Drop the source lines of the extract item, the five fixed items and the three items that stay. The source group headings (`First`, `Next`, ...) go; the order stays
- [x] put each item in the section of its own `worth` (the front matter decides if the source README disagrees). The items that the source README does not list (`20261216-autopilot-tests-read-the-repository-config.md` and the Go item) go at the end of `Later`
- [x] keep a short section `## Existing plans` with the three completed designs and plans of the source as pinned GitHub URLs and the PR links; drop the line about the base branch of `cc-stuff`
- [x] tests: each item file has exactly one README link, in the section of its `worth`; the README holds no link to a missing file (the release test checks that too)
- [x] run `python3 -m unittest tests.test_backlog_items tests.test_autopilot_release tests.test_autopilot_import` - must pass before task 5

### Task 5: Verify acceptance criteria

- [x] count: `ls docs/backlog/20*.md | wc -l` gives 64 (62 moved, the Go item, the item of story 1); list the 62 by the table of the Overview
- [x] run a link check outside the test too: every relative link in `docs/backlog/*.md` resolves (`broken_links` of the test on the real folder is empty)
- [x] `grep` the code, the plugin, the tests and the scripts for `docs/backlog/20...md` names; each name resolves, or it is one of the five items that stories 4, 5, 6 and 8 fix (a reference such as the docstring in `cli/autopilot_driver/timing.py` goes away with that story; do not change it here). Expected non-matches: the fake names `20261206-cache-item.md` and `20261201-item.md` in `tests/test_autopilot_kill.py` are fixtures, not references; skip them. Record any other dangling reference as one backlog file, or fix it if it is one line
- [x] check the quota item links to both Agrouter URLs, and that the Go item has `worth` and `priority`
- [x] run `python3 scripts/validate_plugins.py`
- [x] run the unit run once: `python3 scripts/run_tests.py` (all pass)
- [x] no linter exists in this repository; run `python3 -m py_compile tests/test_backlog_items.py` and keep Python 3.9 syntax in it

### Task 6: Update documentation

- [x] `AGENTS.md`: no change expected (the `docs/backlog/` line of the layout stays true); change it only if the check shows a false line (checked: no change)
- [x] `plugin/README.md` and `README.md`: no change expected; check that they name no backlog count (checked: no count; the named items resolve or belong to a later story)
- [x] the epic file: no edit by hand (the driver keeps the story table); the answer to question 3 stays in this plan

## Post-Completion

- Story 2 runs in parallel and its plan also edits the `docs/backlog/` index (one line for its side finding). Both stories can conflict in `docs/backlog/README.md`. Task 4 rebuilds the index late, so in a conflict keep the rebuilt file of this story, add the story 2 line again, and renumber the list from 1 with no gap.
- Open the pull request. CI runs `scripts/run_tests.py --all` on Ubuntu, macOS and Windows.
- The owner adds the item for `agrouter quota` to `svtlv/agrouter` (the Dependency section of the quota item holds its text). Until then the folder link of the quota item shows the agrouter backlog only.
- The owner removes the moved items from `cc-stuff` when that repository drops Autopilot (outside this story).

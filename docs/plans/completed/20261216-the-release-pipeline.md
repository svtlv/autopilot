# The release pipeline (Story 11)

## Overview
Add the build and release pipeline of the CLI. `scripts/build_release.py` builds one archive for each OS, `checksums.txt` and the Homebrew cask. `.github/workflows/release.yml` runs the dry run, the Homebrew install test and the tag release. Tests check the archives, the cask, the permissions of the workflow files and a real Homebrew install on macOS in CI. No tag is pushed and nothing is published.

## Context
- Epic: `docs/designs/completed/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md` (section "Story 11", "Security", "Versions and compatibility").
- Files involved: `cli/autopilot`, `cli/autopilot.cmd` (launchers; they find `lib/autopilot.py` beside the real file of the launcher), `cli/autopilot.py`, `cli/autopilot_driver/` (its `data/VERSION` holds the CLI version), `LICENSE`, `README.md`, `.github/workflows/tests.yml`, `scripts/run_tests.py` (`INTEGRATION`), `tests/test_autopilot_import.py` (`OUTSIDE_READS`), `tests/test_agents_md.py`, `AGENTS.md`.
- Related patterns: the release workflow of the sister repositories (`~/Projects/agrouter/.github/workflows/release.yml`, `Casks/agrouter.rb`): tag format check, `git merge-base --is-ancestor` against `origin/master`, tests, release with generated notes, cask pull request, no cask update for a pre-release. `tests/test_autopilot_import.py` `Workflow` reads a workflow as text (no YAML parser in the standard library).
- Dependencies: standard library only (Python 3.9 compatible). CI uses `actions/checkout@v7`, `actions/setup-python@v7`, `actions/upload-artifact@v7`, `actions/download-artifact@v8` (the versions that the sister repositories use). `gh` is on each GitHub runner.
- `docs/releases/<tag>.md` (notes file) does not exist yet; story 14 writes `v1.0.0.md`. The publish job uses the file when it exists.
- `Casks/autopilot.rb` is not committed by this story: the first release pull request creates it. `build_release.py` never writes the `Casks/` folder of the repository (it writes below `--out`).

### Decisions of the open questions
- Question 11 (Which Python does the cask require?): the cask has `depends_on formula: "python@3"`. The launcher then finds `python3` in the Homebrew `bin` folder. The Homebrew test shows it (`autopilot --version` and `autopilot doctor` through the link).
- Question 12 (Is a GoReleaser builder usable for a Python tree?): No. GoReleaser builds a compiled program (or a wheel), and this tree has no build target. It would only wrap files that the script can write itself. `build_release.py` stays: it is plain Python, and a test runs it on the three systems.

### Archive layout (one archive for each OS, no CPU split)
- Names: `autopilot_<version>_linux.tar.gz`, `autopilot_<version>_darwin.tar.gz`, `autopilot_<version>_windows.zip`; `<version>` is the line of `cli/autopilot_driver/data/VERSION`.
- Content at the top level of the archive: the launcher (`autopilot` mode 0755 with LF for Linux and macOS, `autopilot.cmd` with CRLF for Windows), `LICENSE`, `README.md`, and `lib/` with `autopilot.py` and `autopilot_driver/` (no `__pycache__`, no `.pyc`).
- The build is repeatable: sorted entries, fixed time stamps, fixed modes, so two builds give equal checksums.
- `checksums.txt` has one line `<sha256>  <file name>` for each archive, sorted.
- The cask has one `on_macos` and one `on_linux` block (URL and `sha256` of the archive of that OS), `depends_on formula: "python@3"`, `binary "autopilot"`, `livecheck` skip and `zap :not_required`. The default URL base is `https://github.com/svtlv/autopilot/releases/download/v#{version}`; `--base-url` replaces it (the Homebrew test uses a `file://` folder).

### Workflow shape (`release.yml`)
- Triggers: `push` of tags `v*`, `pull_request` (paths filter: `cli/**`, `scripts/build_release.py`, `.github/workflows/release.yml`, `Casks/**`, `LICENSE`, `README.md`, `tests/**`, `.python-version`) and `workflow_dispatch`. A pull request or a manual run is the dry run.
- Workflow level: `permissions: contents: read`.
- Jobs with read access only: `check` (tag steps only on a tag: format, `git merge-base --is-ancestor "$GITHUB_SHA" origin/master`, tag equals `v` + `VERSION`), `test` (tag only: `run_tests.py --all --retries 2` on Ubuntu), `build` (all runs: builds the archives, uploads the `dist` artifact), `smoke` (matrix of the three systems: download `dist`, unpack the archive of its OS in a new folder, run `autopilot --version`), `homebrew` (macOS: the real install test).
- Job `publish`: `permissions: contents: write` and `pull-requests: write`, `needs: [check, test, build, smoke, homebrew]`, `if: github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')`. It creates the release with `gh release create` (archives, `checksums.txt`, `--generate-notes`, `--notes-file docs/releases/<tag>.md` when the file exists, `--prerelease` for a tag with a suffix), then opens the cask pull request from `homebrew-<version>` to `master` (not for a pre-release).

## Development Approach
- **Testing approach**: Regular (code first, then tests)
- Complete each task fully before moving to the next
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**
- **Rule for every task:** a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A command that runs the driver runs in such a folder with the isolation variables of "Autopilot Test Isolation" in `AGENTS.md`.
- **Side findings:** fix a small issue inside the scope of this plan now. Record any other real issue as one file in `docs/backlog/` (format in `docs/backlog/README.md`) with one index line, and do not fix it.
- No tag, no release, no push of a branch by any task. The Homebrew install test never runs on a developer machine.
- After each task run only the test files of the changed modules (`python3 -m unittest tests.test_<module>`). Run the unit run once, in the last task.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: The build script

**Files:**
- Create: `scripts/build_release.py`
- Create: `tests/test_build_release.py`
- Modify: `tests/test_autopilot_import.py` (`OUTSIDE_READS`: add `LICENSE` and `scripts/build_release.py` with the reason; `README.md` is already listed, and the launchers are inside `cli/`, so they do not belong in it)

- [x] write `scripts/build_release.py` (standard library, Python 3.9 compatible, one file) with the commands `build [--out DIR] [--base-url URL]`, `check-tag TAG` and `smoke DIST`
- [x] `build`: read the version from `cli/autopilot_driver/data/VERSION`; write the three archives, `checksums.txt` and `Casks/autopilot.rb` below `--out` (default `dist`); repeatable output (sorted entries, fixed time stamps and modes, gzip time 0); skip `__pycache__` and `.pyc`; print the written files
- [x] one constant `TAG_PATTERN` for the tag format (`v` + semantic version, lower case suffix, as in agrouter, with any major version); `check-tag` fails on a bad format and when the tag differs from `v` + `VERSION`
- [x] generate the cask text (design above); the URL base is a parameter
- [x] `smoke` checks only the archive of the current OS; the matrix of the `smoke` job covers the three systems, so each archive is unpacked on its own OS. The content of all three archives is checked in `tests/test_build_release.py`, and the `build` job runs that test file too
- [x] `smoke`: pick the archive of the current OS from `DIST`, unpack it with a member check (no path outside the folder, Python 3.9 has no tar `filter`) in a `tempfile.mkdtemp` folder, check the expected files, run the launcher with `--version` under the isolation environment (temporary `HOME`, `USERPROFILE`, `CODEX_HOME`, `AGROUTER_CONFIG_DIR`, `RALPHEX_CONFIG_DIR`, `AUTOPILOT_CONFIG`, `AUTOPILOT_STATE_DIR`, `AUTOPILOT_MIRROR_FENCE`, `AUTOPILOT_WATCHDOG=off`, `AUTOPILOT_NET_CHECK=on`, `AUTOPILOT_WAKE=off`, no `ORCA_*`), expect `autopilot <VERSION>`; remove only its own folder
- [x] write `tests/test_build_release.py` (imports `autopilot_fence`): content, modes and line endings of each archive; no `__pycache__`, plugin or test file inside; two builds give equal bytes; `checksums.txt` matches the real SHA-256; cask holds the version, both checksums, the `python@3` dependency and `binary "autopilot"`; `--base-url` changes the URLs; `ruby -c` on the cask when `ruby` exists; `check-tag` cases (valid, `1.0.0`, `v1.0`, `v01.0.0`, upper case suffix, version mismatch); the unpack refuses a `../` member; `smoke` unpacks the archive of this OS and prints the version (all in `mkdtemp` folders)
- [x] run `python3 -m unittest tests.test_build_release tests.test_autopilot_import` - must pass before task 2

### Task 2: The Homebrew install test

**Files:**
- Create: `tests/test_release_homebrew.py`
- Do not add `test_release_homebrew` to `INTEGRATION`: the file starts no process outside CI, so its `should_run` unit tests belong to the plain unit run, and the real test skips there and in `--all` of CI (`AUTOPILOT_HOMEBREW_TEST` is unset)

- [x] write a pure function `should_run(env, platform, which)`: true only when `GITHUB_ACTIONS == 'true'`, `AUTOPILOT_HOMEBREW_TEST == '1'`, the platform is `darwin` and `brew` is on the path; the real test class uses `skipUnless` on it, so it skips on a developer machine and in the normal CI test run
- [x] the real test (no fence import, so `brew` keeps its own environment): in a `mkdtemp` folder build the archives with `build_release.py build --base-url file://<folder>`; make a Git repository there with `Casks/autopilot.rb` and one commit; `brew tap local/autopilot-test <folder>`; `brew install --cask local/autopilot-test/autopilot`; register cleanup first (`brew uninstall --cask --force`, `brew untap local/autopilot-test`, remove the own folder)
- [x] check the result: `<brew --prefix>/bin/autopilot` is a link that resolves into the Caskroom; `autopilot --version` prints `autopilot <VERSION>` (the launcher found `lib/` through the link); `autopilot doctor --json` exits 0 and reports a Python of 3.9 or newer (the launcher found Python). Also check that `brew list --formula python@3` succeeds and that `<brew --prefix>/bin/python3` exists, because macOS ships its own `/usr/bin/python3` 3.9 and the Python check alone would pass without the dependency (this tests Question 11). Both calls run in a `mkdtemp` folder with the isolation environment of Task 1 and `PATH` of the Homebrew `bin` folder plus the system folders
- [x] use only the `file://` URL form for the archives (no local web server); if CI shows that Homebrew refuses it, fix it in this story (see Post-Completion)
- [x] write unit tests of `should_run` (each condition off in turn, all on) that run on every system
- [x] run `python3 -m unittest tests.test_release_homebrew` - must pass (the real test skips here) before task 3

### Task 3: The release workflow and the permission test

**Files:**
- Create: `.github/workflows/release.yml`
- Create: `tests/test_release_workflow.py`
- Modify: `tests/test_autopilot_import.py` (`OUTSIDE_READS`: add `.github/workflows/release.yml`)

- [x] write `release.yml` as designed above: `check`, `test`, `build`, `smoke`, `homebrew` and `publish`; checkout steps of the read jobs use `persist-credentials: false`; `check` and `test` call `build_release.py check-tag` and `run_tests.py` only on a tag; `homebrew` sets `AUTOPILOT_HOMEBREW_TEST=1` and runs `python -m unittest tests.test_release_homebrew`; set `PYTHONUTF8` and use `python-version-file: .python-version`; `concurrency` group by ref with no cancel on a tag
- [x] `check` job: checkout with `fetch-depth: 0` and `persist-credentials: false`, then `git fetch origin master` before `git merge-base --is-ancestor "$GITHUB_SHA" origin/master` (a shallow checkout has no `origin/master`; the agrouter workflow does the same)
- [x] `publish` job setup: checkout with `fetch-depth: 0` (the branch step needs `origin/master`; keep the token for the push, so no `persist-credentials: false` here, or use `gh auth setup-git`); `actions/download-artifact` step for `dist` (the job has no archives without it); set the git identity of the bot commit (`user.name` `github-actions[bot]`, `user.email` `41898282+github-actions[bot]@users.noreply.github.com`)
- [x] `publish`: `gh auth setup-git` with `GH_TOKEN`, `gh release create` as designed, then the cask pull request: fetch `origin/master`, switch to a new branch `homebrew-<version>`, copy `dist/Casks/autopilot.rb` to `Casks/autopilot.rb`, commit as `github-actions[bot]`, push, `gh pr create --base master`; skip the cask step for a pre-release
- [x] write `tests/test_release_workflow.py`: a small text parser for the top-level `permissions`, the jobs, and each job `permissions`, `if` and `needs`; checks on the real files `release.yml` and `tests.yml`: workflow level has `contents: read` only; no `write`, `write-all` or `pull_request_target` at workflow level or in any job that a pull request can start (a job whose `if` has no tag condition); exactly one job (`publish`) has write permission, with only `contents: write` and `pull-requests: write`; it needs `check`, `test`, `build`, `smoke` and `homebrew`; its `if` needs a pushed tag; the triggers include a tag push `v*`, `pull_request` and `workflow_dispatch`; the `check` job holds `git merge-base --is-ancestor` and the tag check; the `smoke` matrix holds the three systems; the `homebrew` job runs on macOS
- [x] test the parser on bad texts (write at workflow level, `write-all`, a write job without a tag condition, a write job that misses a needed job) so a regression fails the check
- [x] run `python3 -m unittest tests.test_release_workflow tests.test_autopilot_import` - must pass before task 4

### Task 4: Rules in AGENTS.md

**Files:**
- Modify: `AGENTS.md`
- Modify: `tests/test_agents_md.py`

- [x] add `release.yml` and `build_release.py` to the layout block comments (do not add `Casks/` as a tree entry: the folder does not exist yet and the path check would fail); add a section "Release Pipeline" with the rules: the archive layout and names, one archive for each OS, `Casks/autopilot.rb` comes only from the release pull request (never edit it by hand), `build_release.py` writes below `--out` only, the tag format has one source (`TAG_PATTERN`), the permission rule (read at workflow level, write only in `publish`, which runs only for a pushed tag), the dry run on a pull request and by hand, the Homebrew test runs only in CI (`AUTOPILOT_HOMEBREW_TEST=1`) and never on a developer machine, and the owner steps (allow Actions to open pull requests, push the tag, merge the cask pull request); no story or agent pushes a tag
- [x] add a `Sections` test in `tests/test_agents_md.py` for the new section (key words and the path check still pass)
- [x] run `python3 -m unittest tests.test_agents_md` - must pass before task 5

### Task 5: Verify acceptance criteria

- [x] run the unit run (`python3 scripts/run_tests.py`); the Homebrew test skips on this machine
- [x] run `python3 scripts/validate_plugins.py`
- [x] run `python3 scripts/build_release.py build --out <mkdtemp folder>` then `smoke` on that folder; check the file list by hand
- [x] check that no file of this plan names the old repository (the import test covers `scripts/` and `.github/`)
- [x] confirm the unit run did not write `Casks/`, the state folder or the real home

### Task 6: Update documentation

- [x] update `AGENTS.md` only if Task 5 shows a rule that the tests need (the section is written in Task 4; Task 5 showed no new rule, so no change)
- [x] move this plan to `docs/plans/completed/`

## Post-Completion
Items that need CI or the owner (no checkbox work for the agent):
- Open the pull request and read the CI result: the `build` and `smoke` jobs of `release.yml` on Ubuntu, macOS and Windows, the `homebrew` job on macOS (`brew install --cask`, `autopilot --version`, `autopilot doctor`, uninstall), and `tests.yml` on the three systems. Fix a failure of the `python@3` install on the runner in this story.
- The owner allows Actions to open pull requests in the repository settings before the first tag, and pushes `v1.0.0` after story 14. A pull request that `GITHUB_TOKEN` opens does not start CI; the owner starts it by hand or closes and reopens it.

# Story 12: Install scripts for the Autopilot CLI

## Overview
Add `scripts/install.sh` (Linux and macOS) and `scripts/install-windows.ps1`. Each script installs the CLI release archive that story 11 builds. They follow the agrouter scripts: the latest or a pinned version, the tag check, the SHA-256 check against `checksums.txt`, no root, a user install folder and a `PATH` hint. Each script also checks for Python 3.9+ and prints how to install it when it is missing. Tests install a dry-run archive from a local folder and run the installed `autopilot --version`.

Rules for every task: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small side issue inside the scope of this plan now. Record any other real issue as one file in `docs/backlog/` (format in `docs/backlog/README.md`) with one index line in `docs/backlog/README.md`, and do not fix it.

## Context
- Files involved: `scripts/build_release.py` (archive layout, `TAG_PATTERN`, `smoke_env`, `build`, `read_version`), `cli/autopilot` and `cli/autopilot.cmd` (launchers: they find `lib/autopilot.py` from their own real path and follow symbolic links), `scripts/run_tests.py` (`INTEGRATION`), `AGENTS.md`, `.gitattributes` (it has `*.sh text eol=lf` and no `*.ps1` rule; Task 2 adds the rule)
- Patterns to follow: `/Users/svtlv/Projects/agrouter/scripts/install.sh`, `install-windows.ps1` and `install_test.py` (the fake `uname` and `curl`, the folder with spaces, "a checksum mismatch keeps the old install"); `tests/test_release_homebrew.py` (uses `build_release` and `smoke_env`, no fence import)
- Dependencies: none new. Python 3.9 standard library in the tests. The PowerShell tests need `powershell` (Windows) or `pwsh` (Linux and macOS CI runners have it) and skip when it is missing.

## Settled questions
Open question 13, "Where do the scripts install the files?": answered below.
- The launcher finds `lib/` from its own real path. So a copy of the launcher alone in `~/.local/bin` would not work.
- POSIX: the full archive tree goes to `~/.local/share/autopilot/<version>/`. The user command `~/.local/bin/autopilot` is a symbolic link to the launcher in that folder. The launcher follows links, so it needs no change. Old version folders stay, because a running conductor or a watchdog job holds the path of its entry file.
- Windows: the full archive tree goes to `%LOCALAPPDATA%\Programs\autopilot` (`autopilot.cmd` and `lib\` side by side). That folder is added to the user `PATH`.
- Variables (`AUTOPILOT_VERSION`, `AUTOPILOT_RELEASE_DIR` and `AUTOPILOT_NO_PATH_UPDATE` have the same meaning in both scripts; the folder variables differ, see below): `AUTOPILOT_VERSION` (pinned tag, for example `v1.0.0`; with no value, the latest release), `AUTOPILOT_BIN_DIR` (POSIX only: the folder of the link, default `~/.local/bin`), `AUTOPILOT_INSTALL_DIR` (Windows only: the whole install folder, default `%LOCALAPPDATA%\Programs\autopilot`; the POSIX script ignores it and the Windows script ignores `AUTOPILOT_BIN_DIR`), `AUTOPILOT_DATA_DIR` (POSIX only: the folder of version folders, default `${XDG_DATA_HOME:-~/.local/share}/autopilot`), `AUTOPILOT_RELEASE_DIR` (a local folder with the archive and `checksums.txt`, for an offline install and for tests; it needs `AUTOPILOT_VERSION`), `AUTOPILOT_NO_PATH_UPDATE=1` (Windows only: do not write the user `PATH` in the registry; tests set it).
- The two folder variables have different names on purpose: one name for a link folder on POSIX and for a whole install folder on Windows would be a trap. Each script prints this in its usage text, and story 14 documents both names.
- The tag format has one source, `TAG_PATTERN` in `build_release.py`. The scripts hold a copy of the pattern, and a test runs one table of tags through the scripts and through `TAG_PATTERN`. Both must agree. (Unlike agrouter, any major version is valid.)

## Development Approach
- **Testing approach**: Regular (script first, then tests)
- Complete each task fully before moving to the next
- Keep the PowerShell script compatible with Windows PowerShell 5.1 (the `irm | iex` case) and ASCII only
- No change to the launchers, the driver or the release workflow
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**
- No `AUTOPILOT_STATE_DIR` or real home folder is used in a test: each subprocess gets `build_release.smoke_env(work)` plus the variables of the script, all below its own `mkdtemp` folder

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: scripts/install.sh and its tests

**Files:**
- Create: `scripts/install.sh` (mode 100755, LF)
- Create: `tests/test_install_scripts.py`
- Modify: `scripts/run_tests.py` (add `test_install_scripts` to `INTEGRATION` with its reason)

- [x] write `install.sh` in the style of the agrouter script (`#!/bin/sh`, `set -eu`, `fail()`, the tool check for `curl tar awk sed grep mktemp mkdir rm mv ln find`, the `uname` map to `linux` or `darwin`, `sha256sum` or `shasum -a 256`)
- [x] check Python 3.9+ before any download: try `python3`, `python`, then `py -3`, as the launcher does. On failure print `autopilot needs Python 3.9 or newer` with the install steps (macOS: `brew install python` or python.org; Debian and Ubuntu: `sudo apt install python3`; Fedora: `sudo dnf install python3`) and exit 1
- [x] take the tag from `AUTOPILOT_VERSION`, or from the `releases/latest` API of `svtlv/autopilot`. Check it with the copy of `TAG_PATTERN` (`invalid release tag`). With `AUTOPILOT_RELEASE_DIR` and no version, fail with a clear message
- [x] get `autopilot_<version>_<os>.tar.gz` and `checksums.txt` (`curl` from `https://github.com/svtlv/autopilot/releases/download/<tag>/`, or `cp` from `AUTOPILOT_RELEASE_DIR`). Check the 64-hex checksum and the SHA-256 (`missing or invalid checksum`, `checksum mismatch`)
- [x] list the archive before any extraction: `tar -tzf` for the names and `tar -tvzf` for the type character of each entry. Refuse an absolute path, a `..` segment, and a symbolic link or hard link entry (`unsafe archive member`). Only then extract into a new staging folder inside the data folder (same file system), so a hostile member cannot write outside it
- [x] after extraction, check the tree again: no symbolic link (`find -type l`), the launcher is a regular file, and `lib/autopilot.py` exists. Run the staged launcher with `--version` and `PYTHONDONTWRITEBYTECODE=1`, so no `__pycache__` enters the staged tree (the installed tree must equal the archive, and no `.pyc` may record the staging path). The line must equal `autopilot <version>`; otherwise fail. Do all this before any change of an existing install
- [x] swap the staging folder into `<data>/<version>` in this order: rename an existing `<data>/<version>` aside to `<data>/<version>.old.<pid>`, `mv` the staging folder in, then remove the old folder. When the `mv` fails, rename the old folder back and fail. Keep all other version folders
- [x] replace the link `<bin>/autopilot`: refuse with `[ -d "$bin/autopilot" ]` (it follows links, so a link to a folder is refused too, and `mv` never acts on a folder) and refuse when it is a regular file that is not a link (for example a copied launcher or a Homebrew file; the message names the path and says to remove it first). Otherwise make a new link under a temporary name in `<bin>` and `mv -f` it over the old link. Remove the staging folder and any `.old.<pid>` folder on exit and on a signal
- [x] running flows: an upgrade to a new version never touches the old version folder, so a running conductor or watchdog job keeps its entry file and only new commands use the new link. A reinstall of the same version renames the folder for a short moment, so the script prints the note `do not reinstall the same version while a flow runs` and a test checks the note
- [x] print `Installed <tag> to ...`. Print the `PATH` hint when the bin folder is not on `PATH`. Print a note when `command -v autopilot` finds another `autopilot` first (for example a Homebrew one)
- [x] write the test file with `tempfile.mkdtemp` per test and cleanup of only that folder. Each subprocess gets `build_release.smoke_env(work)` plus the variables of the script. Build the real release once per class with `build_release.build` into its own folder. Skip the `sh` tests on `win32`
- [x] test: an install from `AUTOPILOT_RELEASE_DIR` with `AUTOPILOT_BIN_DIR` set to a folder with spaces. The link points into `<data>/<version>`, and the installed command prints `autopilot <version>` through the launcher
- [x] test: the default paths with only `HOME` set to a temp folder (and no `XDG_DATA_HOME`), then a second install of the same version, and a second version that keeps the first folder
- [x] test: a checksum mismatch and a missing checksum fail, and an existing install and its link stay unchanged. A failed swap (an unwritable data folder) keeps the old version folder. A regular file or a folder at `<bin>/autopilot` is refused and stays unchanged. A staged tree has no `__pycache__` after the install
- [x] add the helper `craft_release(dest, version, members, modes=None)` to the test file. It takes a new folder `dest` of the test, writes `autopilot_<version>_<os>.tar.gz` with `tarfile` (explicit `TarInfo` entries: mode 0755 for the launcher and folders, 0644 for files; a member may be a symbolic link, a hard link, an absolute path or a `..` path), and writes the matching `checksums.txt` with the SHA-256 of that archive. A bad-archive test builds its own archive with it and never edits the shared release folder that `build_release.build` made once per class
- [x] test: a bad archive fails and installs nothing, with `craft_release` (a symbolic link in the tree, a hard link, an absolute path, a `..` path, a missing launcher, a `VERSION` that differs from the tag). For the path and link members, a marker file outside the staging folder is not written
- [x] test: one table of tags through the script and through `build_release.TAG_PATTERN` agree (`v2.0.0` valid; `1.0.0`, `v1.0`, `v1.0.0-RC1` and an empty latest answer invalid)
- [x] test: the latest lookup with a fake `curl` and `uname` (agrouter style, tools in a temp folder at the front of `PATH`), an unsupported OS, and a missing Python (fake `python3`, `python` and `py` that exit 1): the text names the install steps and nothing is installed
- [x] test: the `PATH` hint appears only when the bin folder is not on `PATH`. `install.sh` is LF only, starts with `#!/bin/sh`, and has mode 100755 in the Git index (as `tests/test_autopilot_launcher.py` checks the launcher)
- [x] run `python3 -m unittest tests.test_install_scripts` - must pass before task 2

### Task 2: scripts/install-windows.ps1 and its tests

**Files:**
- Create: `scripts/install-windows.ps1` (ASCII only, LF)
- Modify: `.gitattributes` (add `*.ps1 text eol=lf`)
- Modify: `tests/test_install_scripts.py`

- [x] write the script as one `& { ... }` block like the agrouter script (`$ErrorActionPreference = "Stop"`, `Set-StrictMode`, TLS 1.2, `$ProgressPreference`)
- [x] check Python 3.9+ first: try `python3`, `python`, then `py -3`, as `autopilot.cmd` does. Run each check inside `try`/`catch` with a local `Continue`, so a Store stub or a stderr line does not stop the script under 5.1. On failure throw `autopilot needs Python 3.9 or newer` with the steps (`winget install Python.Python.3.13` or python.org)
- [x] take and check the tag as in `install.sh` (same pattern; use `-cnotmatch`). Download `autopilot_<version>_windows.zip` and `checksums.txt` with `Invoke-WebRequest`, or `Copy-Item` from `AUTOPILOT_RELEASE_DIR`. Check the SHA-256 with `Get-FileHash`
- [x] extract with `Expand-Archive` into a new temp folder. Check that `autopilot.cmd` and `lib\autopilot.py` exist. When `$env:OS -eq 'Windows_NT'`, run the extracted launcher with `--version` and `$env:PYTHONDONTWRITEBYTECODE = '1'` (no `__pycache__` in the staged tree) and compare to `autopilot <version>` before any change of the install folder. Elsewhere skip the run (a `.cmd` cannot run there)
- [x] copy the launcher, `lib\`, `LICENSE` and `README.md` into the install folder (default `%LOCALAPPDATA%\Programs\autopilot`). Replace in a safe order: move the old `lib\` to `lib.old`, copy the new `lib\`, and on any copy error delete the partial `lib\`, move `lib.old` back and `throw`. Copy the launcher to a temporary name and rename it over the old one in the same guarded step. After success delete `lib.old`. When the move fails because a running `autopilot` holds a file, the old install stays whole and the message says to close it and retry. A running flow keeps working through its own open files until that move. Add the folder to the user `PATH` unless `AUTOPILOT_NO_PATH_UPDATE=1`. Remove the temp folder in `finally`
- [x] tests (skip when no `powershell` on Windows or `pwsh` elsewhere; run with `-NoProfile -ExecutionPolicy Bypass -File`, `build_release.smoke_env(work)`, `AUTOPILOT_NO_PATH_UPDATE=1`, `LOCALAPPDATA` in a temp folder): an install with `AUTOPILOT_INSTALL_DIR` set to a folder with spaces, the default path below the temp `LOCALAPPDATA`, and a reinstall. A failed copy (a read-only target file, or a fake failure switch in the test) restores the old `lib\` and leaves no `lib.old`
- [x] tests: on Windows run the installed `autopilot.cmd --version` and compare the line. Elsewhere check the tree only (a `.cmd` cannot run there)
- [x] tests: checksum mismatch and missing checksum keep an existing install. The tag table agrees with `TAG_PATTERN`. A missing Python (fake `python3`, `python` and `py` that exit 1: `.cmd` files on Windows, executable `sh` files elsewhere) prints the install steps and installs nothing
- [x] test: the script text is one block that `irm | iex` accepts: it starts with `& {`, has no top-level `param` block, no `exit` and no `Read-Host`, and reports each failure with `throw`. It is ASCII only, LF only, and `.gitattributes` has the `*.ps1 text eol=lf` rule. The `-File` tests alone do not cover the `iex` mode, so this text check is required
- [x] test: the script does not write the user `PATH` when `AUTOPILOT_NO_PATH_UPDATE=1` (check the text path of the switch; no test reads or writes the registry)
- [x] run `python3 -m unittest tests.test_install_scripts` - must pass before task 3. Note: no PowerShell exists on the planning machine, so these tests may skip there and CI on the three systems is the real check (done: ran with PowerShell 7.7.1 from a temp folder on macOS; the Windows-only tests skip here)

### Task 3: Verify acceptance criteria

- [x] check the done-when lines: a dry-run archive from `build_release.build` installs from a local folder through each script, and the installed `autopilot --version` prints `autopilot <version>` (POSIX in the sh tests, Windows in the PowerShell test) (done: sh tests pass; the PowerShell tests skip here as no pwsh is on PATH, CI checks them)
- [x] run the unit run: `python3 scripts/run_tests.py` (802 tests, 0 failed)
- [x] run the integration file of this story: `python3 -m unittest tests.test_install_scripts` (do not run `--integration` or `--all`: CI runs them)
- [x] run `python3 scripts/validate_plugins.py`
- [x] (none found) if the work found a real issue outside this scope, record it as one file in `docs/backlog/` with one index line, and do not fix it

### Task 4: Update documentation

**Files:**
- Modify: `AGENTS.md`

- [ ] in the Repository Layout block, add `install.sh` and `install-windows.ps1` to the `scripts/` line
- [ ] under "Release Pipeline" add a short "Install Scripts" part: the folders and variables above, that old version folders stay, that the tag format copy is checked against `TAG_PATTERN` by `tests/test_install_scripts.py`, the two folder variables (`AUTOPILOT_BIN_DIR` on POSIX, `AUTOPILOT_INSTALL_DIR` on Windows) and why they differ, how an upgrade treats a running flow, and that a test or a shell command that runs a script uses the full isolation set of `build_release.smoke_env(work)` (both scripts run the driver with `--version`), plus its own `AUTOPILOT_BIN_DIR`, `AUTOPILOT_INSTALL_DIR` and `AUTOPILOT_DATA_DIR` below the same temp folder, `LOCALAPPDATA`, and `AUTOPILOT_NO_PATH_UPDATE=1` (never run a script with the real home)
- [ ] no README change: story 14 writes the install guide
- [ ] run `python3 -m unittest tests.test_agents_md tests.test_helper_script_layout` - must pass

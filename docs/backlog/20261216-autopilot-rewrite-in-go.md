---
worth: later
added: 2026-12-16
finding_key: autopilot-rewrite-in-go
priority: P3
---
# Rewrite the Autopilot CLI in Go

## Evidence

CLI 1.0.0 stays Python with the standard library only. The decision log of [the epic that moved Autopilot to this repository](../designs/completed/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md) records this choice: a rewrite first would delay the move. The epic adds this item to note the work back.

The sister repositories `svtlv/agrouter` and `svtlv/ralphex` are Go programs. They release with GoReleaser on a pushed tag `v*`. Autopilot uses a Python build script and `gh` instead. This is a release choice of the project: GoReleaser can also build Python wheels and source distributions with `uv`. The rewrite removes this difference.

This item touches the whole tree, so it has no `where:`. Do not start it before the owner asks.

## Acceptance criteria

None of these criteria starts the work. Each names a change that the rewrite causes.

- [ ] Archives: build one archive for each OS and CPU (`linux`, `darwin` and `windows`, each with `amd64` and `arm64`) and not one for each OS. A binary replaces the launcher, `autopilot.cmd` and `lib/`.
- [ ] Release: GoReleaser replaces `scripts/build_release.py` and the `gh` steps of `.github/workflows/release.yml`. The tag checks, the tests, `checksums.txt`, the notes and the cask pull request stay. Update the dry run and the permission test to match.
- [ ] Cask: give one URL and one checksum for each CPU. Remove the Python formula dependency.
- [ ] `scripts/install.sh` and `scripts/install-windows.ps1`: pick the archive by CPU. Remove the Python 3.9+ check. Install one binary (`autopilot`, `autopilot.exe`) with no `lib/` folder. Keep the tag check, the SHA-256 check and the install with no root.
- [ ] Plugin and hooks: `hook.sh` looks for `autopilot.exe` and not `autopilot.cmd`. The range of accepted CLI versions stays the same data file.
- [ ] Upgrade: the binary replaces a Python install at the same path. The 2.2.1 fixture and the state files stay readable.
- [ ] Repository: `.python-version`, the `Python 3.9+` rule and the standard-library rule leave `AGENTS.md`. CI gets Go build and test jobs. The Python tests become Go tests or run as a conformance suite.

## Related work

- [The epic that moved Autopilot to this repository](../designs/completed/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md): its decision log keeps the CLI in Python for 1.0.0 and its Go item points here.
- Story 11 (the release pipeline) and story 12 (the install scripts) of the epic build the Python archives and the scripts that this item replaces.

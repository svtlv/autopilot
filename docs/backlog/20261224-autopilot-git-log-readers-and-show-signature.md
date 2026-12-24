---
worth: yes
added: 2026-12-24
where: cli/autopilot_driver/epicmerge.py:250
finding_key: autopilot-git-log-show-signature
priority: P3
---
# Read `git log` output with no signature lines

## Evidence

With `log.showSignature=true` in the Git config of the user, `git log` writes signature lines into its output. `epicsync.base_merges` passes `--no-show-signature`. Other readers of `git log` do not: `rebuild.py` splits each line into four parts and then raises `ValueError`. `steps.commit_on` and `publish.py` compare whole lines, so they do not find a signed commit. `epicmerge.py` and `changerun.py` also parse this output.

## Acceptance criteria

- [ ] Each `git log` call whose output the driver parses passes `--no-show-signature`.
- [ ] A test with `log.showSignature=true` and a signed commit covers one reader that compares lines.

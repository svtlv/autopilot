---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/configfile.py:27
finding_key: config-writes-drop-acls-on-macos-and-windows
priority: P3
---
# Keep the ACL of a config file on macOS and Windows when the driver replaces it

## Evidence

`configfile.write_atomic` writes a temporary file and moves it over the old file. `copy_access` copies the mode and the POSIX ACLs. It does not copy an ACL on macOS or Windows.

So the new file gets the ACL that its folder gives. A file-specific ACL of the old file is lost. When the folder gives more access than the old file, other users can read a secret.

The callers that can write a secret are the setup of the classifier key and of the notifications (`userconfig.apply`), `config-changes --set` (`configwrite.apply`) and the setup of a repository (`setupwrite`). `config-set` and `config-unset` write such a file in place and keep its ACL.

Found in a code review of the plan `20261224-make-the-number-of-active-epic-stories-configurable.md`.

## Acceptance criteria

- [ ] `write_atomic` keeps the ACL of the old file on macOS and on Windows, or it fails and keeps the old file.
- [ ] A test on each of the two systems sets an ACL on a config file, writes the file and compares the ACL.

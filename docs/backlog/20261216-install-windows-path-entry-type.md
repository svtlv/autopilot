---
worth: yes
added: 2026-12-16
where: scripts/install-windows.ps1:200
finding_key: install-windows-path-entry-type
priority: P3
---
# Keep the expandable entries of the user PATH in the Windows install script

## Evidence

`scripts/install-windows.ps1` reads the user `Path` with `[Environment]::GetEnvironmentVariable`, which expands names such as `%USERPROFILE%`. It writes the list back with `SetEnvironmentVariable`, which stores a plain string. An entry like `%USERPROFILE%\bin` becomes a fixed path, and the registry value type changes from `REG_EXPAND_SZ` to `REG_SZ`. This happens only when the install folder is not on the user `Path` yet.

## Acceptance criteria

- [ ] The script reads the raw `Path` value (`DoNotExpandEnvironmentNames`) and writes it back as `REG_EXPAND_SZ`, with the new folder added.
- [ ] Other programs still see the change (the environment change is broadcast, as `SetEnvironmentVariable` does).
- [ ] A Windows CI test checks that an expandable entry stays expandable.

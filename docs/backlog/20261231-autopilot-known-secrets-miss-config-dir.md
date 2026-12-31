---
worth: yes
added: 2026-12-31
where: cli/autopilot_driver/decidejob.py (known_secrets)
finding_key: autopilot-known-secrets-miss-config-dir
priority: P3
---
# Read the folder of `--config-dir` for the known secrets of a decision

## Evidence

A run with `--config-dir <folder>` reads its global runner config from that folder. `gate.config_paths` follows this rule, and the output filter of the supervisor uses it. `decidejob.known_secrets(repo)` uses `ini.cli_config_paths(repo)` only, so it reads the default global config and `.ralphex/config`.

A secret that is only in the config of the `--config-dir` folder is not a known value there. The callers of `known_secrets` can miss it: the job of a decision model, a change request, a side task and the input of the report model. The other checks of these texts (secret keys and secret arguments) do not change.

The problem was found in the code. It was not reproduced.

## Acceptance criteria

- [ ] For a flow or session with `--config-dir`, `known_secrets` also gives the secrets of the config of that folder.
- [ ] A test with a secret that is only in that config refuses or hides it.

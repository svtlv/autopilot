---
worth: yes
added: 2026-12-30
where: cli/autopilot_driver/common.py:41
finding_key: autopilot-brew-upgrade-removes-the-folder-of-a-running-flow
priority: P2
---
# Keep a running flow alive through `brew upgrade`

## Evidence

The driver starts each of its processes with the full path of its entry file (`common.SCRIPT`). A running conductor, a supervisor and the watchdog job hold that path. The Homebrew cask installs each version into its own folder (`Caskroom/autopilot/<version>/lib`), and `brew upgrade` removes the old folder. So a process of a running flow cannot start the driver again after the upgrade.

The setup gate offers this upgrade. It recommends to continue while a session is live (`active_sessions_all`), but the recommendation does not stop the user: a yes runs `brew upgrade` while the flow runs. A user can also run the command by hand, with no question at all.

The install script for Linux and macOS keeps the old version folder, so it has no such problem.

Related: [the job of a pending decision](20261216-decision-job-names-the-old-cli-after-an-upgrade.md) and [a conductor that the question does not see](20261230-autopilot-doctor-sessions-miss-a-waiting-conductor.md).

## Acceptance criteria

- [ ] A flow that runs during `brew upgrade` goes on, or the upgrade step does not start until the flow is held.
- [ ] A test removes the folder of the entry file of a running flow and checks the result.

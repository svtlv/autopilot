---
worth: later
added: 2026-12-16
where: cli/autopilot_driver/decidelegacy.py:38
finding_key: decision-job-names-the-old-cli-after-an-upgrade
priority: P3
---
# Repair a pending decision whose job names a CLI version that is gone

## Evidence

The job of a decision model (`decisions/<id>/job.md`) names the driver with its full path: `decidejob.command_line` writes `common.SCRIPT`, which is the resolved path of `autopilot.py`. The Homebrew cask installs each version into its own folder (`Caskroom/autopilot/<version>/lib/autopilot.py`), and an upgrade removes the old folder.

So an upgrade of the CLI while a decision is open leaves a job that names a path that is gone. A resume and the retry use the same job bytes. The model cannot run a driver command, the decision settles `gave-up`, and the user gets the driver question.

`decide.legacy_repair` repairs this state for a job of the 2.2.1 plugin only. `decidelegacy.old_paths` gives no path for a job of the CLI, as the plan of story 13 says (`20261216-upgrade-from-the-old-plugin.md`).

Found while the work on that plan. It needs an upgrade in the short time of an open decision, and the driver question is a safe end.

## Acceptance criteria

- [ ] A decision whose job names a driver path that is gone gets a new `job.md` and a new start, also when a version of the CLI wrote the job.
- [ ] The start that the repair replaces does not count against `decision_retries` (`decidetries.counted_starts`).
- [ ] A test has a job of the CLI whose driver path is gone, and a job whose driver path exists, which stays.

---
worth: yes
added: 2026-12-19
where: plugin/README.md:75
finding_key: plugin-readme-names-cli-1-0-0
priority: P3
---
# Update the lines of `plugin/README.md` that name CLI 1.0.0 as the current CLI

## Evidence

Story 5 sets the CLI version to 1.1.0. It does not edit `plugin/README.md`, because a change under `plugin/` must raise the plugin version. Lines 75, 80, 727, 943 to 945 and 959 still name CLI 1.0.0, the tag `v1.0.0` and the range `>=1.0.0,<2.0.0` as current. The section "What Is New in 2.4.0" does not name the side-work features.

## Acceptance criteria

- [ ] Story 6 (it raises the plugin minimum to 1.1.0) changes these lines to CLI 1.1.0, the tag `v1.1.0` and the new range.
- [ ] "What Is New in 2.4.0" names the `side` commands, the side items of `flow recover`, the `side` field of the report and `flow cleanup` of side worktrees.

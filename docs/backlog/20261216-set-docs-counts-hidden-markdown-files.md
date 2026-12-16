---
worth: later
added: 2026-12-16
where: cli/autopilot_driver/docsconfig.py:179
finding_key: set-docs-counts-hidden-markdown-files
priority: P3
---
# Make `set-docs` and `doc_drift` skip hidden Markdown files like the wrapper

## Evidence

`set_docs` and `doc_drift` list the files of a doc folder with `Path.glob('*.md')`. That list includes a hidden file such as `.notes.md`. The Bash wrapper (`.ralphex/scripts/codex-agrouter.sh`) uses the shell glob `"$root/$dir"/*.md`, and this glob skips hidden files.

So `set-docs --doc-dirs docs/x` puts `docs/x/.notes.md` into `claude_args`, but the Bash wrapper never passes it. Claude and Codex then read different docs, and `doc_drift` does not report it.

The Windows wrapper (`codex-agrouter.py`, started by `codex-agrouter.cmd`) does not have this difference. It uses `Path.glob('*.md')`, which includes hidden files. So the driver list is right for the `.cmd` wrapper and wrong only for the `.sh` wrapper.

Found while a review of `tests/test_agents_md.py` (plan `20261216-agent-context-agents-md-claude-md-and-the-doc-settings.md`). The test skips hidden files only when `codex_command` ends in `.sh`, so it reports this difference.

## Acceptance criteria

- [ ] `set_docs` and `doc_drift` skip files whose name starts with a dot when they list a doc folder for a `.sh` wrapper. They keep these files for a `.cmd` wrapper.
- [ ] A test of `docsconfig` has a hidden `.md` file in a doc folder. The list for a `.sh` wrapper does not hold it. The list for a `.cmd` wrapper holds it.

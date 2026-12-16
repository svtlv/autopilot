---
worth: yes
added: 2026-12-16
where: plugin/skills/autopilot/SKILL.md:2
finding_key: autopilot-skill-frontmatter-yaml
priority: P3
---
# Make the frontmatter of each skill valid YAML

## Evidence

The frontmatter of two skill files is not valid YAML. The `description` is a plain value with no quotes, and it holds a colon and a space ("at the epic: the", "the user: a triage question" and similar text). A strict YAML parser reads that as a second mapping:

```
plugin/skills/autopilot-run/SKILL.md: mapping values are not allowed in this context at line 2 column 321
plugin/skills/autopilot/SKILL.md: mapping values are not allowed in this context at line 2 column 366
```

The other three skill files parse. The same text is in `svtlv/cc-stuff` at 05cea83 (autopilot 2.2.1). Claude Code loads both skills today, so its parser is tolerant. No check was made with the parser of Codex or of another host.

`scripts/validate_plugins.py` accepts both files, because it reads the frontmatter line by line. The external review of Story 1 saw this in its second round on 2026-12-16. That round ended early because of a usage limit, and the parse errors above were checked again by hand with Ruby (`YAML.safe_load`).

## Acceptance criteria

- [ ] A strict YAML parser reads the frontmatter of each SKILL.md, and the description text stays the same
- [ ] validate_plugins.py refuses a plain description that holds a colon and a space, with the standard library only

## Related work

- Story 8 of the epic changes the skills, so it can fix this too

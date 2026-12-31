# Epic Format

The design step of the runner (`ralphex --design`) writes the epic in the
svtlv design format: a head status table, the overall design, then one story
per future plan. `AP design check <file>` reads the required parts and the
story fields. Its verdict must be `ready` before the design-review
question. A decision model of the event `design-format` fixes a format
problem (the event `design-format` of the decision model).

```
 # title ─► head table ─► story table markers ─► Goal, Non-goals ─► Today ─► Target architecture
     ─► Implementation stories (graph, Note, ### Story ...)
     ─► Open questions, settled per story ─► Decision log ─► Risks and owner actions
```
**Note:** this is the order of the parts in the file. The driver checks
every part of the diagram. An epic can have more parts, for example
Components or Security: the check does not read them.

## The Required Parts

`design check` finds each part by its heading. A heading can have any
level, a number (`## 1. Goal`) or a `§`. A missing part is one problem of
the check, with a fix hint.

| Part | What `design check` reads | Problem when it is missing |
|---|---|---|
| status table | A `\| \| \|` table under the title, before the first `##` heading, with a `\| Status \| ... \|` row | `missing the status table` |
| Goal | A heading `Goal` or `Goals` | `missing section: Goal` |
| Non-goals | A heading `Non-goals` or `Non goals` | `missing section: Non-goals` |
| Today | A heading `Today` or `Current state` | `missing section: Today` |
| Target architecture | A heading `Target architecture` | `missing section: Target architecture` |
| Implementation steps | A heading `Implementation stories` or `Implementation steps`, with the graph of the story dependencies in a code block and one `**Note:**` line under the graph | `missing section: Implementation steps`, `has no graph`, `has no **Note:**` |
| Open questions | A heading `Open questions`. Its table assigns each row to a story (a `Story` or `Step` column) and has the columns `Proposed default` and `Effect` | `missing section: Open questions`, `has a table with no column`, `has a list and no table` |
| Decision log | A heading `Decision log`. Its table has the columns `Alternatives considered`, `Why` and `Decided by` | `missing section: Decision log`, `has a table with no column`, `has a list and no table` |
| Risks and owner actions | A heading `Risks and owner actions` | `missing section: Risks and owner actions` |

The story sections are in the part Implementation steps, one `### Story
<id> — <title>` section per story ("Story Rules"). The title of the epic is
its first `# ` heading. The file name gives the slug of the integration
branch `epic/<slug>`.

## The Parts for the Owner

The owner approves the epic from an explanation that the driver writes with
no model. The driver takes its text from these parts of the epic. Write
them for a reader who does not know the code.

| Part | Content |
|---|---|
| `**Why:**` of a story | The reason for this story: what is wrong or missing without it |
| `**Owner sees:**` of a story | What the owner sees after this story. When nothing changes for the owner, say so |
| `Proposed default` of an open question | The answer that the story takes when the owner gives none |
| `Effect` of an open question | What the proposed default changes for the owner |
| `Alternatives considered` of a decision | The other options, or `none` |
| `Why` of a decision | The reason for the decision |
| `Decided by` of a decision | `user` or `agent` |
| Risks and owner actions | What can go wrong, and each step that only the owner can do. When there is none, say so |

`design check` requires these parts before the approval only. An epic that
the user accepted before these parts existed still starts: `design start`
and `flow rebuild` do not require them. A section with no question or no
decision needs no table. One sentence is sufficient, for example `No open
question.`

## Story Rules

- One story is one plan of about ten tasks or fewer and one pull request.
  It ships alone and keeps the system working.
- The scope bullets name the components and the behaviour that change.
  The first 2000 characters of the scope go into the plan description.
- A story depends only on what it needs: the code, the data or the API
  of an earlier story. Stories without a dependency run in parallel, at
  most 3 at a time by default. The autopilot config key
  `[epic] max_active_stories` changes this number.
- The graph shows the same dependencies as the `**Depends on:**` lines.
- Each `**Done when:**` is one result that someone can check.

| Field | Format |
|---|---|
| Heading | `### Story <id> — <title>`. The ID is a number with an optional letter (`6a`). An em dash, an en dash or a hyphen is correct. `### Step <id>` (svtlv) also parses. |
| `**Depends on:**` | `none`, or IDs with commas or "and": `2, 3`. `Story 1` is correct. Text in parentheses is ignored: `3, 6a (chat plumbing)`. Put it on the line under the heading. |
| `**Why:**` | One line, also as a list item. Text on the next lines continues it, as for `**Done when:**`. |
| `**Owner sees:**` | The same form as `**Why:**`. |
| `**Done when:**` | One line, also as a list item (`- **Done when:** ...`). Text on the next lines continues it, until a list item, a table or a heading. |

Each story has one line of each field. A field in a code block does not
count. Every other line of the story section is its scope. The `**Why:**`
and `**Owner sees:**` lines are also part of the scope, so the plan of the
story gets them.

## The Story Table

The driver writes the story table between `<!-- autopilot:steps -->` and
`<!-- /autopilot:steps -->` at `design start` and after each `design
merge`: Story, Title, Depends on, State, Plan, Branch, PR. Do not edit
it: the driver writes it again and never reads it back. When the markers
are missing, the driver adds them under the head table.

## Convert an svtlv Design

The svtlv designs have most required sections, but their steps have no
`**Depends on:**` lines, and some have no `**Done when:**` line. They also
have none of "The Parts for the Owner". `AP design check` reports each one,
for example:

```
Step 1 has no **Depends on:** line: add "**Depends on:** none" or the ids of the steps it needs ...
Step 8 has no **Done when:** line: add one "**Done when:** <a result someone can check>" line ...
Step 1 has no **Why:** line: add one "**Why:** <the reason for this story>" line ...
Decision log has a table with no column "Decided by": add it (`user` or `agent`)
```

1. Run `AP design check <file>` and keep its problems.
2. For each step, find the arrows into it in the graph of the
   implementation steps section (§11 in the svtlv example). Add
   `**Depends on:** <ids>`, or `none` when no arrow comes in, on the line
   under the step heading.
3. For a step without a `**Done when:**` line, add one as the last scope
   bullet. Take it from the scope of the step: a result that someone can
   check.
4. Add "The Parts for the Owner". Take each text from the design. When the
   design does not give a fact, write `not given`: do not guess it.
5. Keep the `### Step` headings and every other line as they are.
6. Run `AP design check` again until the verdict is `ready`. Compare its
   `waves` with the graph.

The svtlv example (multi-user digest) has this graph:

```
1 Crawler catalog ──▶ 2 Distributor ──┬──▶ 5 CoreAI wiring ──▶ 6a Actions + commands ──▶ 6b Setup + recommendations ──▶ 8 Cleanup
                      3 UserService ──┤                         └──▶ 7 Memory in chat ───────────────────────────────────┘
                      4 Scheduler ────┘
```
**Note:** steps 3 and 4 have no arrow into them, so they need nothing.
Step 5 has arrows from 2, 3 and 4. Step 8 has arrows from 6b and 7.

| Step | Depends on |
|---|---|
| 1 | none |
| 2 | 1 |
| 3 | none |
| 4 | none |
| 5 | 2, 3, 4 |
| 6a | 5 |
| 6b | 6a |
| 7 | 6a |
| 8 | 6b, 7 |

The waves are then `1, 3, 4` → `2` → `5` → `6a` → `6b, 7` → `8`. Step 8
(Cleanup) has no `**Done when:**` line. The conversion adds one from its
scope (the scope bullets are shorter here than in the example). It also adds
the two lines for the owner:

```markdown
### Step 8 — Cleanup
**Depends on:** 6b, 7
**Why:** the new flow replaced the legacy routing, RPCs and fields, and nothing uses them.
**Owner sees:** no change in the digests. The documents describe the final services.

- Delete the `SaveDigest` legacy routing, the deprecated RPCs, the legacy Kafka fields and the replaced `TriggerDigest` fields.
- Update the AGENTS.md start order and the dependency table, the architecture docs, and the `.ralphex/config` `--doc=` list.
- **Done when:** no legacy routing, deprecated RPC or replaced field named above is left in the code, and AGENTS.md, the architecture docs and the `.ralphex/config` docs list describe the final services.
```

---
name: autopilot-setup
description: This skill should be used when the user runs "/autopilot-setup" or "$autopilot-setup", or asks to "set up autopilot", "install the plan runner", "install or upgrade ralphex.windows", "install agrouter", "configure model routing for this repo", "set the classifier API key", "choose models and effort for autopilot", "configure autopilot for this repository", "reconfigure autopilot", "change the models for this repo", "switch this repo to the Codex executor", "update the routing docs", "set up autopilot notifications", "check the autopilot setup" or "ask me about the new settings". It guides the user through installing or upgrading the plan runner and model router, putting the classifier key into the global user config, and writing a repository-specific config with the chosen models, efforts or routing.
argument-hint: "[tools | key | repo | reconfigure] (default: check the setup, then ask)"
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, AskUserQuestion
metadata:
  version: "2.31.0"
---

# Autopilot Setup

Check the setup first. Then guide the user to a complete one: the tools,
one of two model choices and the configs of this repository.

| Choice | Needs |
|---|---|
| 1. Agrouter chooses the model for each step (Recommended) | agrouter and a classifier key |
| 2. Fixed models, no Agrouter and no key | nothing more |

The repository gets full configs for its tools: `.ralphex/config`,
`.autopilot/config` and, with choice 1, `.agrouter/config`. They are
committed, so a clone runs the same way for a user with no global config.
Only the classifier key stays outside the repository. The setup
commands write the configs. No command and no chat step reads, asks for or
prints a key.

Start setup with `/autopilot:autopilot-setup` (Claude Code),
`$autopilot-setup` (Codex) or "use the autopilot-setup skill" (other hosts).

```
1 check ─┬─ new ──────► 2 choice ─► 3 tools ─► 4 config ─► 5 key ─► 6 notifications ─┐
         ├─ ready ────► start (default), or update something ────────────────────────────┤
         └─ problems ─► fix them (Recommended), or update something ─────────────────────┤
                         original request ◄─ 7 final check ◄─ anything else? ◄───────────┘
```
**Note:** setup always checks first and follows one of three paths. Nothing
that works changes without a pick of the user. Each path ends with the final
check and the original request.

## Paths

Resolve from the directory holding this `SKILL.md`:

| Item | Path |
|---|---|
| CLI finder | `../../scripts/find_cli.py` (`AP` below = the absolute path that `where` prints) |
| Tool list, tool table and the check result (Stages 1 and 3) | `references/tool-check.md` |
| Classifier and key (Stages 2 and 5, choice 1) | `references/classifier-key.md` |
| Install commands (Stage 3) | `references/install.md` |
| Config table and recipes of choice 1 (Stage 4) | `references/config-recipes.md` |
| Repository config questions and writes (Stages 2 and 4) | `references/repo-config.md` |
| Response times (Stage 4b) | `references/response-times-setup.md` |
| Notifications (Stage 6) | `references/notifications.md` |
| Final check (Stage 7) | `references/final-check.md` |
| Questions after a new version | `references/config-updates.md` |
| Reconfiguring | `references/reconfigure.md` |
| Windows scripts and PowerShell commands | `../autopilot/references/windows.md` |

Read the references of a stage before that stage. Before the first `AP` call,
run `python3 <skill-dir>/../../scripts/find_cli.py where` once, with `<skill-dir>` the
folder of this `SKILL.md` (`py -3` on Windows if `python3` is missing). On exit code 0,
`AP` is the absolute path that it prints (quote it): run that path directly, and do not
run the finder again. On any other exit code, or when Python cannot start the finder,
follow "When the Driver Cannot Start" in `references/tool-check.md`. When the CLI fails
with a Python error (for example a `SyntaxError` or a missing standard-library name),
tell the user to update Python to the latest stable version.

The finder has one more command: `python3 <skill-dir>/../../scripts/find_cli.py plugin`,
with the same `<skill-dir>`. Stage 1 runs it. It needs no CLI and looks for none, so
`where` stays the only CLI lookup.

## Interaction Rules

- Ask one decision at a time. Every setup question is untimed, except the
  offer of an optional config change. So the tool install, the classifier,
  the key, the repository config and each reconfigure pick have no time
  limit: nothing expires, and no default is taken. A dialog is allowed only
  when the user wrote in the last 5 minutes, and the turn must start from
  their message (AskUserQuestion in Claude Code, recommended option first,
  marked "(Recommended)"). Else ask in plain text with numbered options
  ("Showing a Question" in `../autopilot/references/hosts.md`). Nothing
  follows a question: end the turn after it.
- The offer of an optional config change uses the `preflight` response
  time, plain text and no dialog (`references/config-updates.md`).
- Keep the original request with its arguments. The user does not type it
  again.
- Show every install command and get a yes before running it.
- Never print a secret. Use `AP config-show` (redacts) to display configs;
  never `cat` them.
- Explain each stage in one or two sentences before acting.

## Stage 1 — Check

1. Run `AP setup check --json`. It installs nothing. It gives `case`,
   `models`, `choices`, `tools`, `ralphex`, `configs` and `items`.
2. Find the tools that this repository needs to build and test ("Find the
   Repository Tools" in `references/tool-check.md`). Write them as "The Tool
   List" there says, into a temporary file outside the repository. Outside a
   Git repository, skip this step and leave out `--repo-tools`.
3. Run `AP --version`. With CLI 1.4.0 or newer, run
   `python3 <skill-dir>/../../scripts/find_cli.py plugin` for the plugin
   options of step 4; on another exit code, add none. With an older CLI, add
   no plugin option and show the upgrade step of "Autopilot CLI" in
   `references/install.md`.
4. From the repository root, run
   `AP doctor --json --latest --setup --repo-tools <list> --plugin-version <V> --plugin-marketplace <M> --plugin-host <host> -- <runner flags>`.
   `<host>` is `claude` (Claude Code) or `codex` (Codex); another host leaves
   out `--plugin-host`. The finder prints the other two plugin options. The
   runner flags are those after `--` in the original request. With none,
   leave out `--`.
5. Say the case (`case`) in one line, then ask its question. A required
   `setup_gate` item of `doctor` turns `ready` into `problems`:

| Case | Line | Question |
|---|---|---|
| `new` | "Autopilot is not set up yet." | The executor and the model choice. Do Stages 2 to 7 in order |
| `ready` | "Autopilot is ready." | Start (default), or update something |
| `problems` | "The setup has problems:" and each `required` and `optional` item of `setup_gate` with its fix | Fix them (Recommended), or update something |

Act on the case and show the state as "Reading the Check Result" in
`references/tool-check.md` says. An argument is a pick. After the check, do
only its part, then Stage 7: `tools` is Stage 3, `key` is Stages 2 and 5,
`repo` is Stages 2 and 4, `reconfigure` is Reconfigure Mode.

With `tools` from the setup gate, keep the accepted `updates` entries for
Stage 3. The `doctor` report of Stage 1 does not replace them and adds none.

## Reconfigure Mode

Follow `references/reconfigure.md`. Every property that the user does not
pick stays exactly as it is. A full pass from scratch is `repo`.

## Stage 2 — Executor and Model Choice

1. Ask the executor, Claude or Codex ("Questions" in `references/repo-config.md`).
2. Run `AP setup models --json` and ask the one model question. Use the
   `label` and the `needs` sentence of each row of `choices`. Mark choice 1
   "(Recommended)". An existing repository keeps its present choice
   (`models` of the check) unless the user picks a change.
3. Choice 1 asks the classifier: TypeSafe (Recommended) or OpenAI ("Ask for
   the Classifier" in `references/classifier-key.md`).

Only ask, and keep the answers. Stage 4 writes them. Choice 2 needs neither
agrouter nor a key: Stage 3 does not install agrouter, and Stage 5 is skipped.

## Stage 3 — Tools

`<choice>` is the answer of Stage 2. With no Stage 2, use `models` of the
Stage 1 check. When it is null, run `AP setup check --json` without `--models`.

Run `AP setup check --json --models <choice>`. Install what `items` and the
`missing` rows of the choice list, with the command of each `fix`, after a
yes for each. Follow `references/tool-check.md` for the tool table and
`references/install.md` for ralphex.windows and agrouter. Check again after
each install. When setup cannot install a tool, show the commands and wait for
"done".

Then upgrade each accepted update, the CLI before the plugin. Follow "Updates
of Autopilot and Its Plugin" in `references/install.md` for the `autopilot` and
`plugin` entries. After each upgrade, check the new version (`AP --version`,
`claude plugin list`, `codex plugin list`). When the version did not change,
say so. After a plugin update, say that a new session loads it.

For an unusable `claude` or `codex`, follow "An Unusable Agent" in
`references/tool-check.md`.

## Stage 4 — Config

1. Run `AP setup repo --executor <answer> --models <choice> --json`. For
   choice 1 add `--classifier <answer>`. Show `files` and `values`.
2. Choice 1 with `missing` rows: the command wrote everything that it could,
   and `.agrouter/config` is `pending`. Show each `fix`, and do Stages 3 and
   5. Then run the same command again. When the user
   does not fix it, say what is missing and offer choice 2 with `alternative`.
   Run `alternative` only after a yes. Never change the choice alone.
3. Follow `references/repo-config.md` for the docs, the reviews and the
   checks. Before and after the write, show `cli.session_resume`, `warnings`
   and `notes` of `AP doctor --json`.
4. Choice 2: run the `doctor` command of Stage 1 again. It must list no
   `agrouter` and no `classifier_key` item.
5. Show "The Config Table" of `references/config-recipes.md`.

## Stage 4b — Response Times (optional)

Follow `references/response-times-setup.md`. It asks how autopilot starts an
implementation: ask before each one (default), or implement without asking
(`decide = 0`). It then offers to change the other response times, in the
config of this repository or of the user.

## Stage 5 — Key (choice 1)

Follow "Ask for the Key" in `references/classifier-key.md`: write the
provider with `AP classifier --provider <answer>`, then give the file, the
line and the editor command, wait for "done" with no time limit, and check
`key_set`. While it is false, ask again. The user types the key in their own
terminal. Never ask for it in the chat and never print it. A user who wants
no key picks choice 2. Then offer `chmod 600` for each file of
`readable_secret_files`.

## Stage 6 — Notifications (optional)

Follow `references/notifications.md`. Ask whether ralphex sends notifications:
none (default), Telegram, Slack, email, a webhook or a custom script. An
existing user sees the channels that are on and can keep, change or turn them
off. The values go only into the global ralphex config. A test message goes
out only after a yes.

## Stage 7 — Final Check

The last step of each path. Follow `references/final-check.md`.

1. Ask whether to set up anything else, also another ralphex setting, with the
   list of Reconfigure Mode. The default is nothing. A pick goes to
   Reconfigure Mode, then ask again.
2. Run `AP setup-check --repo-tools <list> -- <runner flags>`. In a host
   with a sandbox, give it the network and the credentials of the user. In the
   `ready` case, a required problem turns the case into `problems`.
3. Ask before `--routing`: it is one paid router decision. agrouter can send
   the request again when the service is busy, and the yes covers these
   retries.
4. Do the build check. Show one table: ready, the problem or "not checked" for
   each item. Fix each required problem, then check again. An optional problem
   does not block.
5. Only when each required item is ready, say "Setup is complete". Report the
   setup ("Reports for the User" in `../autopilot/references/report.md`) and
   add the account note. Then continue with the original request and its
   arguments.

## Parallel Work

When the host supports subagents, one subagent per tool may check versions
and prepare commands while the user answers the questions. Run the installs
only after the user approves them.

## Output Language

Write all text for the user in ASD-STE100 Simplified Technical English:
chat messages, questions, summaries, reports and the Note under each
diagram. Do not apply it to code, identifiers, file paths, commands, quotes
or error messages. Keep them exactly as they are.

- Use one word for one meaning. Use simple, common words and keep the
  same technical name for the same thing.
- Write sentences of 20 words or fewer for instructions and 25 words or
  fewer for descriptions. Write one instruction in each sentence.
- Use the active voice and simple tenses: present, simple past and simple
  future. Use the imperative for instructions.
- Keep paragraphs to six sentences or fewer. Use lists and tables for
  complex information.
- Use "the" and "a". Do not remove words to make text shorter. Do not use
  more than three nouns together.
- When the user writes in a different language, use that language with
  the same short, simple rules.

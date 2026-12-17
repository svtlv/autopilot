# Upgrade From the 2.2.1 Plugin

In 2.2.1, the driver was a part of the plugin. Now the driver is a program of its own: the `autopilot` command (the CLI). Its first version is 1.0.0. The new plugin (2.3.0) calls the installed CLI.

Your flows continue after the upgrade. You do not have to end them first.

```
keep the ──► install ──► update the ──► list the ──► recover each
state folder  the CLI     plugin         flows        active flow
(section 1)  (section 2)  (section 2)    (section 4)  (sections 4 and 5)
```
**Note:** the first three steps change the programs only. The last two steps find the work that the upgrade stopped and continue it.

These words are in the steps:

| Word | Meaning |
|---|---|
| Flow | One task, from its description to its pull request. `<flow>` is its id, for example `flow-20261216-120051-e454` |
| Conductor | The background process that does each step of a flow |
| Session | One start of the plan runner or of a model. `<session>` is its id |
| Watchdog | The background process that starts lost conductors and sessions again |

The output of the CLI calls the command `AP`. Type `autopilot` in its place.

## 1. Before the Upgrade

- Stop nothing. A flow can run during the upgrade. If one of its processes ends, its records stay, and section 4 continues it.
- Keep the state folder. Do not move, change or delete it.

| System | State folder |
|---|---|
| macOS and Linux | `~/.local/state/autopilot`, or the folder `autopilot` in `XDG_STATE_HOME` |
| Windows | `%LOCALAPPDATA%\autopilot` |
| All, with `AUTOPILOT_STATE_DIR` | The folder in this variable |

If you use `AUTOPILOT_STATE_DIR`, set the same value in the terminal where you run the CLI.

## 2. Install the CLI and Update the Plugin

1. Install the CLI. The `README.md` of the repository has the commands.
2. Open a new terminal and check the version:

   ```bash
   autopilot --version
   ```

   The output is `autopilot 1.0.0` or a later version.
3. Update the plugin to 2.3.0 or later. Do this after step 1, because the new plugin needs the CLI.
4. Start a new chat. An open chat can continue to use the 2.2.1 plugin until you end it.

## 3. One Watchdog

One watchdog serves one state folder. This is also true while an open chat uses the 2.2.1 plugin.

```
job of 2.2.1 ──► the CLI starts or continues work ──► job of the CLI ──► a chat with 2.2.1 keeps it
```
**Note:** the CLI replaces the old job one time. The 2.2.1 plugin does not replace the new job, so the two do not work against each other. A later version of the CLI replaces the job one time too.

To see the watchdog and its job, run:

```bash
autopilot watchdog status
```

| You see | Meaning |
|---|---|
| `state_root` | The state folder that the CLI uses. It must be the folder of section 1 |
| A `driver` path of the old plugin in `job` | No command of the CLI replaced the job. `flow conduct`, `flow watch` and `resume` do it |
| `version` is `2.2.1` and `cli` is `1.0.0` or later | This is correct. The 2.2.1 plugin reads `version`, and the CLI reads `cli` |
| `version` is `2.2.1` and there is no `cli`, but `driver` is the CLI | A chat with 2.2.1 started a dead watchdog again. The CLI replaces the job one more time. Do nothing |

Your sessions continue when the CLI replaces the watchdog.

## 4. Continue a Flow

1. Go to the folder of the repository and list its flows:

   ```bash
   autopilot flow list
   ```

   Do not use `--active`. It hides a flow whose only session is lost. Skip each flow with the state `done` or `stopped`.

2. For each other flow, find what the upgrade stopped:

   ```bash
   autopilot flow recover --flow <flow>
   ```

3. Do what the output says:

   | Output | Do |
   |---|---|
   | `run here: AP flow conduct --flow <flow>` | The conductor is lost. Run `autopilot flow conduct --flow <flow>`. The command runs until the flow ends, so give it its own terminal |
   | `run here: AP resume <session>` | The session is lost. Run `autopilot resume <session>` |
   | `run here:` and another command | Run that command |
   | `BLOCKED` | Do the step in the lines below it |
   | `its conductor runs it` | Do nothing |
   | `its conductor stopped` | Read the log file that the line names and correct the cause. Then run `autopilot flow conduct --flow <flow>` |
   | `no conductor runs it` | Go to "No Conductor Runs It" |
   | `it is done` or `it is stopped` | Do nothing |

4. Watch the flow in a new chat or in a second terminal:

   ```bash
   autopilot flow watch --flow <flow>
   ```

The watchdog can start the lost work before you do. This is not a problem: the work starts only one time.

A session that continues can ask an earlier question again. Answer the new question. The earlier one closes without your answer.

### No Conductor Runs It

Some flows have no conductor record. In these flows, a chat did the steps. The 2.2.1 plugin made them with the setting `driver_steps = off`, and the 2.1.0 plugin made all its flows like this. The watchdog starts a lost session of such a flow again, but no process starts the next step.

The field `kind` of `flow list` shows the type of the flow:

| Flow | Do |
|---|---|
| `simple`, and its run did not start | Run `autopilot flow conduct --flow <flow>`. The conductor uses the plan that is there |
| `simple`, and its run is done | Run `autopilot publish <session>`. Use the id in `sessions` that contains `-run-` |
| `complex` (an epic) | Do not run `flow conduct`, because it can start a second design. Start a new chat with the new plugin. Tell the chat to run and publish each open story by hand |
| A flow that you do not want | Run `autopilot flow stop --flow <flow>` |

## 5. Continue a Pending Decision

Sometimes a flow waits for a decision model. This is a model that answers a question of the plan runner for you. Its job file from 2.2.1 names files of the old plugin. When these files are gone, the model cannot do its work.

1. Run the command of section 4 first:

   ```bash
   autopilot flow recover --flow <flow>
   ```

   It writes a new job file with the same question and starts the model again. The output does not show this.
2. Do what the output says, as in section 4. The conductor reads the result of the model.

Do not run `autopilot resume` for a decision session before step 1. It starts the model with the old job file. The id of such a session contains `-decide-`.

A session that still runs stays as it is. A result that is ready is not lost: the conductor reads it.

**The model cannot start.** For example, the terminal does not find the `claude` command. Then the flow gets one question:

| Answer | Result |
|---|---|
| 1. `Stop the story` (recommended) | The work stops |
| 2. `Try the decision again` | A new model starts. Correct the cause first |

The question takes the recommended answer at its deadline. The default time is 15 minutes. It starts when a chat or a terminal shows the question. If nobody watches the flow, the conductor starts it.

To continue the work, give answer 2 before the deadline. Give it in the chat, in `autopilot flow watch --flow <flow>`, or with these commands:

```bash
autopilot question list --flow <flow>
autopilot question answer <question> --choice 2 --by user
```

`<question>` is the `qid` in the output of the first command.

## 6. What Stays the Same

| Item | After the upgrade |
|---|---|
| The state folder | The same place, the same file names and the same formats. Only `watchdog/job.json` has a new key: `cli` |
| The state mirror | The folder `autopilot-mirror` in the Git folder of the repository, with the same format |
| The ids of flows, sessions and questions | The same |
| A finished flow | The CLI can read it and does not change it, for example with `autopilot report --flow <flow>` |

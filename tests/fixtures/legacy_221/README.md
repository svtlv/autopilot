# The 2.2.1 Fixture

A state folder that the real 2.2.1 driver made: `cc-stuff` at `05cea8310581043dd118ad640e8fe4732211f13c`.
`scripts/make_legacy_fixture.py` ran that driver once with fake programs. Do not edit a file here: a
test compares each file with `MANIFEST.json`.

Build it again into a new folder, then replace this folder with it:

```bash
python3 scripts/make_legacy_fixture.py --source <cc-stuff checkout> --out <new folder>
```

Add it with `git add -f`, because `.gitignore` ignores `*.log` and `*.pid`.

| Path | What it holds |
|---|---|
| `state/` | The state folder: a finished flow, an active flow, a flow with a pending decision, and the files of a dead watchdog |
| `repo/` | The files that the old driver left in the repository with no commit |
| `check_221.py` | The job check of the 2.2.1 watchdog, word for word |
| `MANIFEST.json` | The flow ids, the ignore rules that the old driver added to the repository, the empty folders (Git does not keep them) and the sha256 of each file |

Each path starts with a token. `restore` in `tests/legacy_state.py` replaces it:

| Token | Path |
|---|---|
| `@STATE@` | The state folder |
| `@REPO@` | The repository of the flows |
| `@OLD_PLUGIN@` | The folder of the 2.2.1 plugin |
| `@HOME@` | The home folder |
| `@WORKSPACES@` | The folder of the worktrees |
| `@BIN@` | The folder of the programs `claude`, `ralphex`, `gh` and `ssh` |
| `@PYTHON@` | The Python that ran the driver |

Each process of the fixture is dead: its pid is `2147483646` and its start token is `a process of 2.2.1 that is gone`.
The `job_sha` of a decision is the sha256 of its `job.md`. `restore` changes both together.

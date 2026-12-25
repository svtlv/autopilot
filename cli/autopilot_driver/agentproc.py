"""What the agent process of a run does: it works, its session ended, or it gives no sign of work.

- ENDED: the last entry of the transcript ends the session, no command runs, and all is quiet for
  `agent_exit_wait`. The process should be gone.
- SILENT: no new output and no new transcript entry for `agent_wait`, also in a long command.
- WORKS: everything else. Each doubt gives WORKS: a process table that cannot be read, no agent
  process or two, no transcript that surely belongs to it, an unknown last entry.

This module reads only; `supervisor/` decides what to end. `quiet` is the cheap check that comes
first: it reads no process. `look` then reads the process table in one call.

The agent process is the nearest process below the runner whose program is `claude` or `codex`. The
text of a command line never makes a match, so a wrapper (`agrouter`) is no agent. The command line
of the agent itself names its session (`--session-id`, `--resume`, `resume <id>`). Without a name,
the transcript is the only one of the same folder that began after the process.

A command of the agent is a child process that is a shell. Codex starts `bash -lc <command>`, and
the shell can become that command. So for Codex each child that began after the start of the
session counts too; its MCP servers begin with it.
"""
import datetime
import json
import os
import re
import sys
from collections import namedtuple
from pathlib import Path

from . import place, procinfo, sessioncarry
from .quotadisk import iso_epoch, tail_lines

ENDED, WORKS, SILENT = 'ended', 'works', 'silent'
AGENTS = ('claude', 'codex')
SHELLS = ('sh', 'bash', 'zsh', 'dash', 'ash', 'ksh', 'fish', 'csh', 'tcsh', 'cmd', 'powershell',
          'pwsh')
SLACK_S = 5  # `ps` gives whole seconds, and an entry can have the time just before its process
STARTUP_S = 10  # a child of Codex that began later is a command, not an MCP server
NO_TRANSCRIPT = re.compile(r'\s--(?:no-session-persistence|ephemeral)\b')
SESSION_NAMES = {
    'claude': re.compile(r'\s--?(session-id|resume|r)[=\s]\s*["\']?(' + sessioncarry.UUID.pattern
                         + r')\b'),
    'codex': re.compile(r'\s(resume)\s+["\']?(' + sessioncarry.UUID.pattern + r')\b')}
# the results of a Stop hook that do not send the agent back to work
HOOK_RESULTS = ('hook_success', 'hook_cancelled', 'hook_non_blocking_error',
                'hook_error_during_execution')
WINDOWS_EPOCH_S = 11644473600  # from 1601, where the Windows file time begins, to 1970
# how `lsof` writes a byte that it cannot print, and a backslash
LSOF_ESCAPE = re.compile(rb'\\(?:x([0-9a-f]{2})|\\)')

# started: epoch seconds, None when it is not known (on Windows `start_of` reads it); token: the
# start token of the pid, which `look` reads
Process = namedtuple('Process', 'pid parent name started token', defaults=(None,))
# changed: the newest write of the session, also of its subagents
Transcript = namedtuple('Transcript', 'path changed')
# agent: the Process that `case` is about, None when it is not sure; below: each process below an
# agent that does not work
Look = namedtuple('Look', 'case agent below')
UNSURE = Look(WORKS, None, ())


# the process table -------------------------------------------------------------------------------

def program(command):
    """`claude` for `/opt/bin/claude`, `C:\\bin\\claude.exe` and the login form `-claude`."""
    name = re.split(r'[\\/]', command.strip())[-1].lower().lstrip('-')
    return name[:-4] if name.endswith('.exe') else name


def elapsed(text):
    """The seconds of `[[days-]hours:]minutes:seconds`, the form of `ps`; None for another form."""
    found = re.fullmatch(r'(?:(?:(\d+)-)?(\d+):)?(\d+):(\d+)', text)
    if not found:
        return None
    days, hours, minutes, seconds = (int(part or 0) for part in found.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def process_table(clock):
    """{pid: Process} of all processes, from one call; None when they cannot be read. A process
    that ended and only waits for its parent (a zombie) is left out: it does nothing.

    On macOS, `comm` is the name with which the process was started (`argv[0]`), with its path."""
    if procinfo.ON_WINDOWS:
        argv, env = procinfo.powershell_command(
            'Get-CimInstance Win32_Process | ForEach-Object '
            '{ "$($_.ProcessId) $($_.ParentProcessId) - - $($_.Name)" }')
    else:
        argv, env = ['ps', '-A', '-ww', '-o', 'pid=,ppid=,stat=,etime=,comm='], None
    code, out = procinfo.read_output(argv, env=env)
    if code != 0:
        return None
    table = {}
    for line in out.splitlines():
        parts = line.split(None, 4)  # a program path can hold spaces
        if len(parts) != 5 or not (parts[0].isdigit() and parts[1].isdigit()) \
                or parts[2].startswith('Z'):
            continue
        age = elapsed(parts[3])
        table[int(parts[0])] = Process(int(parts[0]), int(parts[1]), program(parts[4]),
                                       None if age is None else clock - age)
    return table or None


def start_of(process):
    """The start of a process in epoch seconds, or None."""
    if process.started is not None or not procinfo.ON_WINDOWS:
        return process.started
    ticks = process.token or procinfo.win_start_time(process.pid)
    return None if ticks is None else int(ticks) / 1e7 - WINDOWS_EPOCH_S


def below(table, pids):
    """The processes whose parent is one of `pids`."""
    return [p for p in table.values() if p.parent in pids and p.pid not in pids]


def descendants(table, process):
    """Each process below `process`, the parents first. One that began before its parent is no
    child: on Windows a process keeps the pid of its dead parent, which another one can have now."""
    found, level = [], [process]
    while level:
        level = [child for parent in level for child in below(table, {parent.pid})
                 if child != process and child not in found and began_after(child, parent)]
        found.extend(level)
    return tuple(found)


def began_after(process, other):
    """True when both starts are known and `process` did not begin before `other`."""
    start, before = start_of(process), start_of(other)
    return start is not None and before is not None and start >= before - SLACK_S


def find_agent(table, runner):
    """The nearest agent process below the pid `runner`. None with no agent, or with two at the
    same distance."""
    level, seen = below(table, {runner}), {runner}
    while level:
        agents = [p for p in level if p.name in AGENTS]
        if agents:
            return agents[0] if len(agents) == 1 else None
        seen.update(p.pid for p in level)
        level = [p for p in below(table, {p.pid for p in level}) if p.pid not in seen]
    return None


def runs_command(table, agent, start):
    """True when a child of the agent is a command, or can be one (see the module text)."""
    for child in below(table, {agent.pid}):
        if child.name in SHELLS or child.name in AGENTS:
            return True
        if agent.name == 'codex':
            began = start_of(child)
            if began is None or began - start > STARTUP_S:
                return True
    return False


def folder_of(pid):
    """The folder in which process `pid` works. None when it cannot be read, as on Windows."""
    if procinfo.ON_WINDOWS:
        return None
    if sys.platform.startswith('linux'):
        try:
            return os.readlink(f'/proc/{pid}/cwd')
        except OSError:
            return None
    _, out = procinfo.read_output(['lsof', '-a', '-p', str(pid), '-d', 'cwd', '-Fn'])
    path = next((line[1:] for line in out.splitlines() if line.startswith('n/')), None)
    return path and lsof_path(path)


def lsof_path(text):
    """The path that `lsof` wrote as `text`. In the C locale, which a job of macOS can have, it
    writes `\\xc3\\xa9` for `é`."""
    return LSOF_ESCAPE.sub(lambda found: bytes([int(found[1], 16)]) if found[1] else b'\\',
                           text.encode('utf-8')).decode('utf-8', 'surrogateescape')


# the transcripts ---------------------------------------------------------------------------------

def run_folders(meta, cwd=None, resumed_in=None):
    """The folders in which the agent of a session (its session.json) can work. `cwd` is the folder
    in which the runner started. It starts no Git, so it is cheap."""
    folders = [cwd or resumed_in or meta['repo'], resumed_in]
    if meta.get('kind') == 'run':
        folders.append(os.path.join(meta['repo'], '.ralphex', 'worktrees',
                                    place.plan_branch(meta)))
    return list(dict.fromkeys(folder for folder in folders if folder))


def project_folders(folders):
    """The Claude project folders of the run folders. Claude cuts a long name and adds a hash, so
    such a name matches by its start."""
    projects = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude') / 'projects'
    found = []
    for name in dict.fromkeys(sessioncarry.project_name(form) for folder in folders
                              for form in (os.path.realpath(folder), os.path.abspath(folder))):
        if len(name) > sessioncarry.NAME_LIMIT:
            found.extend(sorted(projects.glob(name[:sessioncarry.NAME_LIMIT] + '*')))
        else:
            found.append(projects / name)
    return list(dict.fromkeys(found))  # two long names can match the same folder


def codex_sessions():
    return Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'sessions'


def day_folders(since, clock):
    """The Codex session folders from the local day of `since` to the one of `clock`."""
    day, last = (datetime.date.fromtimestamp(t) for t in (since, clock))
    while day <= last:
        yield codex_sessions() / day.strftime('%Y/%m/%d')
        day += datetime.timedelta(days=1)


def written(paths, since):
    """[(time of the last write, path)] of the files that changed at or after `since`, newest
    first."""
    found = []
    try:
        for path in paths:
            try:
                changed = path.stat().st_mtime
            except OSError:
                continue
            if changed >= since:
                found.append((changed, path))
    except OSError:
        pass  # the folder is gone or cannot be read
    return sorted(found, reverse=True)


def with_subagents(changed, path, since):
    """The newest write of a Claude session: of its transcript or of those of its subagents."""
    subagents = written((path.with_suffix('') / 'subagents').rglob('*.jsonl'), since)
    return max(changed, subagents[0][0]) if subagents else changed


def first_entry(path, wanted):
    """The first entry of a transcript that has the field `wanted`, or {}."""
    left = sessioncarry.HEAD_BYTES
    with open(path, 'rb') as handle:
        while left > 0:
            line = handle.readline(left)
            if not line:
                break
            left -= len(line)
            try:
                entry = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(entry, dict) and entry.get(wanted):
                return entry
    return {}


def newest_change(folders, since, clock):
    """The last write to a transcript of the run folders at or after `since`, or None."""
    times = [with_subagents(changed, path, since) for project in project_folders(folders)
             for changed, path in written(project.glob('*.jsonl'), since)]
    wanted = {sessioncarry.folder_key(folder) for folder in folders}
    rollouts = [item for day in day_folders(since, clock)
                for item in written(day.glob('rollout-*.jsonl'), since)]
    for changed, path in sorted(rollouts, reverse=True):
        try:  # the folder of a day holds the sessions of each run on this machine
            cwd = sessioncarry.rollout_cwd(path)
        except OSError:
            continue
        if cwd and sessioncarry.folder_key(cwd) in wanted:
            times.append(changed)
            break  # the newest one is enough
    return max(times, default=None)


def claude_transcripts(folders, start, clock, name):
    """The Transcripts that can belong to a Claude process that began at `start`: the one with the
    session id `name`, else each one that began after the process in one of `folders`."""
    wanted = {sessioncarry.folder_key(folder) for folder in folders}
    found = []
    for project in project_folders(folders):
        for changed, path in written(project.glob(f'{name or "*"}.jsonl'), start):
            if name is None:
                cwd = sessioncarry.recorded_cwd(path)
                began = iso_epoch(first_entry(path, 'timestamp').get('timestamp'))
                if cwd is None or sessioncarry.folder_key(cwd) not in wanted \
                        or began is None or began < start:
                    continue
            found.append(Transcript(path, with_subagents(changed, path, start)))
    return found


def codex_transcripts(folders, start, clock, name):
    """The same for Codex. A rollout of a subagent has the `session_id` of its main session, so it
    counts for this session and is no second match."""
    wanted = {sessioncarry.folder_key(folder) for folder in folders}
    found, subagents = [], []
    paths = [path for day in day_folders(start, clock) for path in day.glob('rollout-*.jsonl')]
    if name:  # a resumed session goes on in the file of its first day
        paths.extend(codex_sessions().glob(f'*/*/*/rollout-*-{name}.jsonl'))
    for changed, path in written(dict.fromkeys(paths), start):
        cwd = sessioncarry.rollout_cwd(path)
        entry = first_entry(path, 'payload')
        meta = entry.get('payload')
        if not cwd or not isinstance(meta, dict):
            continue
        own, main = meta.get('id'), meta.get('session_id') or meta.get('id')
        if own != main:
            subagents.append((main, changed))
        elif name:
            if own == name:
                found.append((own, changed, path))
        elif sessioncarry.folder_key(cwd) in wanted \
                and (iso_epoch(entry.get('timestamp')) or 0) >= start:
            found.append((own, changed, path))
    return [Transcript(path, max([changed] + [time for main, time in subagents if main == own]))
            for own, changed, path in found]


def transcript_of(agent, command, cwd, folders, start, clock):
    """The Transcript of the agent process, or None when it is not sure. `command` is the command
    line of the process and `cwd` its folder, each None when it cannot be read."""
    if not command or NO_TRANSCRIPT.search(command):
        return None
    names = SESSION_NAMES[agent.name].findall(command)
    # a fork of a session has both options, and it writes to the id of `--session-id`
    ids = {found[1] for found in names if found[0] == 'session-id'} or {found[1] for found in names}
    if len(ids) > 1:
        return None
    search = claude_transcripts if agent.name == 'claude' else codex_transcripts
    # an id names one session on this machine; without an id, only the folder of the process counts
    places = folders if cwd is None else [cwd, *folders] if ids else [cwd]
    try:
        found = search(places, start - SLACK_S, clock, ids.pop() if ids else None)
    except OSError:
        return None
    return found[0] if len(found) == 1 else None


# the last entry ----------------------------------------------------------------------------------

def claude_end(entries):
    """The entry that ends a Claude session, from its `entries`, newest first. None when the last
    turn is no end, or when an entry after it is not known.

    After the last turn come the results of the Stop hooks, `system` entries and notes about the
    session (its title, its cost). Only the notes have no time.
    """
    for entry in entries:
        kind, attachment = entry.get('type'), entry.get('attachment')
        if kind == 'assistant':
            message = entry.get('message')
            ended = isinstance(message, dict) and message.get('stop_reason') == 'end_turn'
            return entry if ended and not entry.get('isSidechain') else None
        hook = kind == 'attachment' and isinstance(attachment, dict) \
            and attachment.get('type') in HOOK_RESULTS
        note = 'timestamp' not in entry and 'message' not in entry
        if not (hook or note or kind == 'system'):
            return None
    return None


def codex_end(entries):
    """The same for Codex: the last entry of a session that ended is `task_complete`."""
    entry = next(iter(entries), {})
    meta = entry.get('payload')
    return entry if isinstance(meta, dict) and meta.get('type') == 'task_complete' else None


def read_entries(path):
    """The entries at the end of a transcript, newest first. A line that is no JSON object gives
    an empty entry with an unknown form."""
    for line in tail_lines(path):
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            entry = None
        yield entry if isinstance(entry, dict) else {'type': None, 'timestamp': None}


def session_ended(agent, path, start):
    """True when the transcript says that this process finished its session. An end from before the
    start of the process belongs to an earlier process of a resumed session."""
    try:
        entry = (claude_end if agent.name == 'claude' else codex_end)(read_entries(path))
    except OSError:
        return False
    stamp = iso_epoch(entry.get('timestamp')) if entry else None
    return stamp is not None and stamp >= start - SLACK_S


# the answer --------------------------------------------------------------------------------------

def younger(process, start):
    """True when `process` began after the one that began at `start`, so it only has the same
    pid. A start that is not known counts as younger."""
    began = start_of(process)
    return began is None or began > start + SLACK_S

def judge(clock, output, changed, slept, ended, command, exit_wait, silent_wait):
    """ENDED, WORKS or SILENT.

    `output` and `changed` are the times of the last output and of the last write to the
    transcript, `slept` the seconds that the machine slept since then. `ended` says that the
    transcript ends the session, `command` that a command of the agent can still run.
    """
    still = clock - max(output, changed) - slept
    if ended and not command and still >= exit_wait:
        return ENDED
    return SILENT if still >= silent_wait else WORKS


def quiet(folders, output, since, slept, wait, clock):
    """The cheap check: True when the run gave no output and wrote to no transcript of its folders
    for `wait` seconds. `since` is the start of the present step; `slept(t)` gives the seconds that
    the machine slept after the time t."""
    if clock - output - slept(output) < wait:
        return False
    changed = newest_change(folders, since, clock)
    return changed is None or clock - changed - slept(changed) >= wait


def look(runner, folders, output, slept, exit_wait, silent_wait, clock):
    """The Look at the agent below the runner process `runner`. `folders` are the `run_folders`,
    for a system that does not tell the folder of a process; `slept` is the one of `quiet`."""
    table = process_table(clock)
    agent = find_agent(table, runner) if table else None
    if agent is None or runner not in table or not began_after(agent, table[runner]):
        return UNSURE
    # each token now, before the slow search: a signal goes only to a process that still has it
    family = [p._replace(token=procinfo.process_token(p.pid))
              for p in (agent, *descendants(table, agent))]
    agent = family[0]
    if agent.token is None:
        return UNSURE  # it ended since the table was read
    start = start_of(agent)
    about = agent, procinfo.process_command(agent.pid), folder_of(agent.pid), folders, start, clock
    transcript = transcript_of(*about)
    if transcript is None:
        return UNSURE
    case = judge(clock, output, transcript.changed, slept(max(output, transcript.changed)),
                 session_ended(agent, transcript.path, start), runs_command(table, agent, start),
                 exit_wait, silent_wait)
    if case == WORKS:
        return Look(case, agent, ())
    # a process can end between the table and its token, and another one can get its pid: the token
    # is then the one of that other process. So a signal needs a table from after the tokens too.
    # The search took time: the agent can also have started to work again
    again = process_table(clock)
    found = find_agent(again, runner) if again else None
    if found is None or found.pid != agent.pid or younger(found, start) \
            or case == ENDED and runs_command(again, found, start) \
            or transcript_of(*about) != transcript:  # a new write, also of a subagent
        return UNSURE
    still = {p.pid for p in descendants(again, found)}
    return Look(case, agent, tuple(p for p in family[1:] if p.pid in still))

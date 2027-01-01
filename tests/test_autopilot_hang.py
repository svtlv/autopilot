"""The three cases of an agent process (it works, its session ended, or it gives no sign of work), and
what the supervisor does when it hangs.

The process table, the transcripts and the clock are fake. No test starts or ends an agent:
`test_autopilot_hang_proc` does that.
"""
import datetime
import itertools
import json
import os
import shutil
import signal
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
from autopilot_driver import (  # noqa: E402
    agentproc, common, events, procinfo, retry, sessioncarry, supervisor)
from autopilot_driver.agentproc import ENDED, SILENT, WORKS  # noqa: E402
from autopilot_driver.supervisor import failure, hang  # noqa: E402
import test_autopilot_netwait as netcase  # noqa: E402  (a module import: no test runs twice)

# the driver keeps the token of this process after its first read: read it before a test fakes
# `process_token`, or each later lock of this process looks like one of an ended process
procinfo.own_token()

CLOCK = 2_000_000_000.0
MIN, HOUR, DAY = 60, 3600, 24 * 3600
EXIT_WAIT, WAIT = 10 * MIN, 4 * HOUR
RUNNER, WRAPPER, AGENT, CHILD = 100, 101, 102, 103
ID_A = '11111111-1111-4111-8111-111111111111'
ID_B = '22222222-2222-4222-8222-222222222222'
CLAUDE = f'/opt/bin/claude -p --output-format stream-json --session-id {ID_A} --print'
CODEX = '/opt/bin/codex exec --json -'


def stamp(at):
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime(
        '%Y-%m-%dT%H:%M:%S.000Z')


def turn(reason, at=0, **more):
    return {'type': 'assistant', 'timestamp': at, 'message': {'role': 'assistant',
                                                              'stop_reason': reason}, **more}


def hook(kind):
    return {'type': 'attachment', 'timestamp': 0,
            'attachment': {'type': kind, 'hookEvent': 'Stop'}}


# what Claude writes after its last turn: the hooks, a summary and notes that have no time
AFTER = (hook('hook_success'), hook('hook_cancelled'),
         {'type': 'system', 'subtype': 'stop_hook_summary', 'timestamp': 0},
         {'type': 'last-prompt'}, {'type': 'cost-state'})
DONE = {'type': 'event_msg', 'timestamp': 0, 'payload': {'type': 'task_complete'}}


class Case(unittest.TestCase):
    """A runner with an agent that began one hour ago. Each time is an age in seconds."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.repo, self.other = self.dir / 'repo', self.dir / 'other'
        self.repo.mkdir()
        self.other.mkdir()
        self.claude, self.codex = self.dir / 'claude', self.dir / 'codex'
        self.rows, self.commands, self.cwd, self.calls = {}, {}, {AGENT: str(self.repo)}, []
        self.tokens = {}  # of a pid that another process has by now
        for patch in (mock.patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': str(self.claude),
                                                   'CODEX_HOME': str(self.codex)}),
                      mock.patch.object(procinfo, 'ON_WINDOWS', False),
                      mock.patch.object(procinfo, 'read_output', self.answer),
                      mock.patch.object(procinfo, 'process_token', self.token),
                      mock.patch.object(agentproc, 'folder_of', self.cwd.get)):
            patch.start()
            self.addCleanup(patch.stop)
        self.process(RUNNER, 1, '/usr/bin/ralphex', 3 * DAY)
        self.process(WRAPPER, RUNNER, 'agrouter', HOUR)

    def token(self, pid):
        return self.tokens.get(pid, f'start of {pid}')

    def answer(self, argv, env=None):
        """The fake `ps`: the table of all processes, or the command line of one."""
        self.calls.append(argv)
        if '-A' in argv:
            return 0, '\n'.join(self.rows.values())
        command = self.commands.get(int(argv[argv.index('-p') + 1]))
        return (0, command + '\n') if command else (1, '')

    def process(self, pid, parent, name, age, command=None, state='S'):
        days, rest = divmod(int(age), DAY)
        text = f'{days}-{rest // HOUR:02}:{rest // MIN % 60:02}:{rest % 60:02}'
        self.rows[pid] = f'{pid:>7} {parent:>7} {state:<4} {text} {name}'
        self.commands[pid] = command

    def agent(self, command=CLAUDE, age=HOUR, parent=WRAPPER):
        self.process(AGENT, parent, command.split()[0], age, command)

    def write(self, path, entries, age):
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(dict(e, timestamp=stamp(CLOCK - age + e['timestamp']))
                            if e.get('timestamp') is not None else e) for e in entries]
        path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        os.utime(path, (CLOCK - age, CLOCK - age))
        return path

    def transcript(self, *end, sid=ID_A, cwd=None, age=20 * MIN, began=HOUR - 2):
        """A Claude transcript that began `began` seconds ago, with its last write `age` ago."""
        cwd = cwd or self.repo
        first = {'type': 'user', 'timestamp': age - began, 'cwd': str(cwd),
                 'message': {'role': 'user'}}
        name = sessioncarry.project_name(os.path.realpath(cwd))
        return self.write(self.claude / 'projects' / name / f'{sid}.jsonl',
                          [{'type': 'session-owner'}, first, *end], age)

    def rollout(self, *end, sid=ID_A, main=None, cwd=None, age=20 * MIN, began=HOUR - 2):
        """The same for Codex, in the folder of the local day on which the session began."""
        meta = {'type': 'session_meta', 'timestamp': age - began,
                'payload': {'id': sid, 'session_id': main or sid, 'cwd': str(cwd or self.repo)}}
        day = datetime.datetime.fromtimestamp(CLOCK - began)
        name = f'rollout-{day:%Y-%m-%dT%H-%M-%S}-{sid}.jsonl'
        return self.write(self.codex / 'sessions' / f'{day:%Y/%m/%d}' / name, [meta, *end], age)

    def look(self, output=20 * MIN, slept=0, folders=None):
        found = agentproc.look(RUNNER, folders or [str(self.repo)], CLOCK - output,
                               lambda since: slept, EXIT_WAIT, WAIT, CLOCK)
        self.assertEqual(found.agent and found.agent.pid, None if found.agent is None else AGENT)
        return found.case


class Cases(Case):
    def test_the_answer_is_a_function_of_its_values(self):
        def judge(output, changed, slept=0, ended=False, command=False):
            return agentproc.judge(CLOCK, CLOCK - output, CLOCK - changed, slept, ended, command,
                                   EXIT_WAIT, WAIT)
        for case, values in (
                (ENDED, dict(output=EXIT_WAIT, changed=EXIT_WAIT, ended=True)),
                (ENDED, dict(output=WAIT, changed=WAIT, ended=True)),  # it ends less than SILENT
                (WORKS, dict(output=EXIT_WAIT - 1, changed=DAY, ended=True)),
                (WORKS, dict(output=DAY, changed=EXIT_WAIT - 1, ended=True)),
                (WORKS, dict(output=EXIT_WAIT, changed=EXIT_WAIT, ended=True, command=True)),
                (WORKS, dict(output=WAIT - 1, changed=WAIT - 1)),
                (SILENT, dict(output=WAIT, changed=WAIT)),
                (SILENT, dict(output=WAIT, changed=WAIT, command=True)),
                (SILENT, dict(output=WAIT, changed=WAIT, ended=True, command=True)),
                (WORKS, dict(output=DAY, changed=DAY, slept=DAY - MIN, ended=True)),
                (WORKS, dict(output=-MIN, changed=-MIN, ended=True))):  # the clock went back
            with self.subTest(case=case, **values):
                self.assertEqual(judge(**values), case)

    def test_a_claude_session_that_ended_with_a_live_process(self):
        self.agent()
        self.transcript(turn('end_turn'), *AFTER)
        self.assertEqual(self.look(), ENDED)
        self.assertEqual(self.look(slept=15 * MIN), WORKS)
        self.assertEqual(self.look(output=MIN), WORKS)
        self.process(CHILD, AGENT, 'node', HOUR)  # an MCP server runs no command
        self.assertEqual(self.look(), ENDED)

    def test_a_background_command_after_the_last_turn(self):
        self.agent()
        self.transcript(turn('end_turn'), *AFTER)
        self.process(CHILD, AGENT, '/bin/bash', 30 * MIN)
        self.assertEqual(self.look(), WORKS)
        self.process(CHILD, AGENT, '/bin/bash', 30 * MIN, state='Z')  # it ended already
        self.assertEqual(self.look(), ENDED)

    def test_a_long_command_works_until_the_end_of_the_agent_wait(self):
        self.agent(age=DAY)
        self.process(CHILD, AGENT, 'bash', 5 * HOUR)
        self.transcript(turn('tool_use'), age=WAIT - MIN, began=DAY - 2)
        self.assertEqual(self.look(output=WAIT - MIN), WORKS)
        self.transcript(turn('tool_use'), age=WAIT, began=DAY - 2)
        self.assertEqual(self.look(output=WAIT), SILENT)
        self.assertEqual(self.look(output=WAIT, slept=MIN), WORKS)

    def test_an_unknown_last_entry_is_no_end(self):
        self.agent()
        for end in ([turn('tool_use')], [turn('stop_sequence')],
                    [turn('end_turn', isSidechain=True)],
                    [turn('end_turn'), {'type': 'user', 'timestamp': 0, 'message': {}}],
                    [turn('end_turn'), hook('hook_blocking_error')],  # the hook sends it back
                    [turn('end_turn'), {'type': 'queue-operation', 'timestamp': 0}], []):
            with self.subTest(end=end):
                self.transcript(*end)
                self.assertEqual(self.look(), WORKS)
        path = self.transcript(turn('end_turn'))
        with open(path, 'a', encoding='utf-8') as handle:
            handle.write('{"type": "assis')  # half a line
        os.utime(path, (CLOCK - 20 * MIN,) * 2)
        self.assertEqual(self.look(), WORKS)

    def test_a_codex_session(self):
        self.agent(CODEX)
        self.rollout({'type': 'event_msg', 'timestamp': 0, 'payload': {'type': 'token_count'}})
        self.assertEqual(self.look(), WORKS)
        self.rollout(DONE)
        self.assertEqual(self.look(), ENDED)
        self.process(CHILD, AGENT, 'node', HOUR - 1)  # an MCP server begins with the session
        self.assertEqual(self.look(), ENDED)
        self.process(CHILD, AGENT, 'pytest', 30 * MIN)  # the command replaced its shell
        self.assertEqual(self.look(), WORKS)

    def test_the_transcripts_of_the_subagents_count(self):
        self.agent()
        path = self.transcript(turn('end_turn'))
        self.write(path.with_suffix('') / 'subagents/workflows/wf_1/agent-1.jsonl', [], MIN)
        self.assertEqual(self.look(), WORKS)
        self.agent(CODEX)
        self.rollout(DONE)
        self.rollout(DONE, sid=ID_B, main=ID_A)
        self.assertEqual(self.look(), ENDED)  # a subagent is no second match
        self.rollout(sid=ID_B, main=ID_A, age=MIN)
        self.assertEqual(self.look(), WORKS)


class Match(Case):
    """Which process is the agent, and which transcript is the one of this process."""

    def test_a_wrapper_is_no_agent(self):
        self.process(WRAPPER, RUNNER, '/x/codex-agrouter.sh', HOUR, f'bash codex exec {CLAUDE}')
        self.assertIsNone(agentproc.look(RUNNER, [str(self.repo)], 0, lambda since: 0, 1, 1,
                                         CLOCK).agent)
        self.agent()
        self.transcript(turn('end_turn'))
        self.process(CHILD, AGENT, 'node', HOUR)
        self.process(104, CHILD, 'claude', HOUR)  # deeper: the nearest one is the agent
        self.assertEqual(self.look(), ENDED)

    def test_no_sure_agent_gives_works(self):
        self.transcript(turn('end_turn'))
        self.process(AGENT, 1, 'claude', HOUR, CLAUDE)  # not below the runner
        self.assertEqual(self.look(), WORKS)
        self.agent()
        self.assertEqual(self.look(), ENDED)
        self.process(CHILD, WRAPPER, 'codex', HOUR, CODEX)  # two at the same distance
        self.assertEqual(self.look(), WORKS)
        del self.rows[CHILD]
        self.agent(age=4 * DAY)  # older than its runner: on Windows the pid of a dead parent
        self.assertEqual(self.look(), WORKS)
        self.agent()
        with mock.patch.object(procinfo, 'read_output', return_value=(None, '')):
            self.assertEqual(self.look(), WORKS)
        self.commands[AGENT] = None  # the command line cannot be read
        self.assertEqual(self.look(), WORKS)

    def test_the_session_id_of_the_command_line_names_the_transcript(self):
        self.agent()
        self.transcript(turn('tool_use'))
        self.transcript(turn('end_turn'), sid=ID_B)  # another session in the same folder
        self.assertEqual(self.look(), WORKS)
        self.agent(CLAUDE.replace(ID_A, ID_B))
        self.assertEqual(self.look(), ENDED)
        self.agent(f'/opt/bin/claude --resume {ID_A} --session-id={ID_B} --fork-session -p')
        self.assertEqual(self.look(), ENDED)
        self.agent(f'/opt/bin/claude --resume {ID_A} --resume {ID_B}')
        self.assertEqual(self.look(), WORKS)

    def test_the_only_new_transcript_of_the_folder_without_an_id(self):
        self.agent('/opt/bin/claude -p')
        self.transcript(turn('end_turn'), cwd=self.other)
        self.transcript(turn('end_turn'), sid=ID_B, began=2 * HOUR)  # it began before the process
        self.assertEqual(self.look(folders=[str(self.repo), str(self.other)]), WORKS)
        self.transcript(turn('end_turn'))
        self.assertEqual(self.look(), ENDED)
        self.agent('/opt/bin/claude -p --no-session-persistence')  # it writes no transcript
        self.assertEqual(self.look(), WORKS)
        self.agent('/opt/bin/claude -p')
        self.transcript(turn('end_turn'), sid=ID_B)  # two matches, also when both ended
        self.assertEqual(self.look(), WORKS)

    def test_the_folder_of_a_worktree_run(self):
        work = self.repo / '.ralphex/worktrees/cache'
        work.mkdir(parents=True)
        self.agent('/opt/bin/claude -p')
        self.transcript(turn('end_turn'), cwd=work)
        self.assertEqual(self.look(), WORKS)  # the process works in the repository
        self.cwd[AGENT] = str(work)
        self.assertEqual(self.look(), ENDED)
        self.cwd[AGENT] = None  # it cannot be read: the folders of the run
        self.assertEqual(self.look(), WORKS)
        meta = {'kind': 'run', 'repo': str(self.repo), 'target': 'docs/plans/20261224-cache.md',
                'argv': ['ralphex', '--worktree']}
        self.assertEqual(self.look(folders=agentproc.run_folders(meta)), ENDED)
        self.assertEqual(agentproc.run_folders(dict(meta, kind='plan'), 'here', 'there'),
                         ['here', 'there'])

    def test_a_long_run_folder(self):
        work = '/' + 'long-name-' * 22 + 'cache'  # Claude cuts the name and adds a hash
        project = sessioncarry.project_name(os.path.realpath(work))[:sessioncarry.NAME_LIMIT]
        self.agent()
        try:
            self.write(self.claude / 'projects' / f'{project}-1x2y' / f'{ID_A}.jsonl',
                       [turn('end_turn')], 20 * MIN)
        except OSError as error:
            if os.name != 'nt':
                raise
            raise unittest.SkipTest(f'no long path here: {error}')
        self.cwd[AGENT] = work
        self.assertEqual(self.look(folders=[work + '-2']), ENDED)  # both match one folder

    @unittest.skipIf(os.name == 'nt', 'a link needs a right there')
    def test_a_run_folder_behind_a_link(self):
        (self.dir / 'private/var/repo').mkdir(parents=True)
        (self.dir / 'var').symlink_to(self.dir / 'private/var')  # as on macOS
        run = [str(self.dir / 'var/repo')]
        self.cwd[AGENT] = real = os.path.realpath(run[0])  # `lsof` gives the real path
        for command, write in ((CLAUDE, self.transcript), ('/opt/bin/claude -p', self.transcript),
                               (CODEX, self.rollout)):
            with self.subTest(command=command):
                self.agent(command)
                write(DONE if write == self.rollout else turn('end_turn'), cwd=real)
                self.assertEqual(self.look(folders=run), ENDED)
        self.assertEqual(agentproc.newest_change(run, CLOCK - HOUR, CLOCK), CLOCK - 20 * MIN)

    def test_a_codex_rollout_of_yesterday(self):
        self.agent(CODEX, age=DAY)
        self.rollout(DONE, began=DAY - 2)
        self.rollout(DONE, sid=ID_B, cwd=self.other)  # another run on this machine
        self.assertEqual(self.look(), ENDED)
        self.rollout(sid=ID_B)
        self.assertEqual(self.look(), WORKS)

    def test_a_resumed_session(self):
        self.agent(f'/opt/bin/codex exec --json resume {ID_A} -')
        self.rollout(DONE, began=5 * DAY)  # it goes on in the file of its first day
        self.assertEqual(self.look(), ENDED)
        self.agent(CLAUDE.replace('--session-id', '--resume'), age=15 * MIN)
        path = self.transcript(turn('end_turn', at=-10 * MIN), began=DAY)
        self.assertEqual(self.look(), WORKS)  # no write since the process began
        os.utime(path, (CLOCK - 12 * MIN,) * 2)
        self.assertEqual(self.look(), WORKS)  # the end is the one of the earlier process


class CheapCheck(Case):
    def quiet(self, output=DAY, slept=0):
        return agentproc.quiet([str(self.repo)], CLOCK - output, CLOCK - HOUR,
                               lambda since: slept, EXIT_WAIT, CLOCK)

    def test_it_reads_the_output_and_the_transcripts_only(self):
        self.assertTrue(self.quiet())
        self.assertFalse(self.quiet(output=MIN))
        self.assertFalse(self.quiet(output=20 * MIN, slept=15 * MIN))
        self.transcript(age=MIN)
        self.assertFalse(self.quiet())
        path = self.transcript(age=20 * MIN)
        self.assertTrue(self.quiet())
        self.write(path.with_suffix('') / 'subagents/agent-1.jsonl', [], MIN)
        self.assertFalse(self.quiet())
        self.assertEqual(self.calls, [])

    def test_a_codex_run_in_another_folder_is_no_activity(self):
        self.rollout(cwd=self.other, age=MIN)
        self.assertTrue(self.quiet())
        self.rollout(sid=ID_B, age=MIN)
        self.assertFalse(self.quiet())


class Table(unittest.TestCase):
    def test_the_table_of_windows(self):
        text = '4 0 - - System\n100 4 - - ralphex.exe\n102 100 - - claude.exe\nnot a process\n'
        ticks = str(int((CLOCK + agentproc.WINDOWS_EPOCH_S) * 1e7))
        with mock.patch.object(procinfo, 'ON_WINDOWS', True), \
                mock.patch.object(procinfo, 'read_output', return_value=(0, text)), \
                mock.patch.object(procinfo, 'win_start_time', return_value=ticks):
            table = agentproc.process_table(CLOCK)
            agent = agentproc.find_agent(table, 100)
            self.assertEqual((sorted(table), agent.pid, agent.name), ([4, 100, 102], 102, 'claude'))
            self.assertAlmostEqual(agentproc.start_of(agent), CLOCK, delta=1)
            with mock.patch.object(procinfo, 'win_start_time', return_value=None):  # it ended
                self.assertAlmostEqual(agentproc.start_of(agent._replace(token=ticks)), CLOCK,
                                       delta=1)
            self.assertIsNone(agentproc.folder_of(102))

    def test_the_table_of_macos(self):
        # the first word of each command line, with its path; a link to the interpreter shows the
        # app that a framework Python starts in its place
        text = ('    1     0 Ss   102-03:04:05 /sbin/launchd\n'
                '  100     1 S        01:02:03 /opt/homebrew/bin/ralphex\n'
                '  101   100 S           60:00 /bin/sh\n'
                '  102   101 S+          59:59 /Users/a b/.local/bin/claude\n'
                '  103   102 Z+          00:05 <defunct>\n'
                '  104   100 S           00:04 /Library/Frameworks/Python.framework/Versions/3.13'
                '/Resources/Python.app/Contents/MacOS/Python\n'
                '  105     1 Ss          00:03 -zsh\n')
        with mock.patch.object(procinfo, 'ON_WINDOWS', False), \
                mock.patch.object(procinfo, 'read_output', return_value=(0, text)):
            table = agentproc.process_table(CLOCK)
        self.assertEqual({pid: row.name for pid, row in table.items()},
                         {1: 'launchd', 100: 'ralphex', 101: 'sh', 102: 'claude', 104: 'python',
                          105: 'zsh'})
        self.assertEqual([CLOCK - table[pid].started for pid in (1, 100, 101)],
                         [102 * DAY + 3 * HOUR + 4 * MIN + 5, HOUR + 2 * MIN + 3, HOUR])
        self.assertEqual(agentproc.find_agent(table, 100), table[102])

    def test_the_folder_of_a_process_on_macos(self):
        def folder(out):
            with mock.patch.object(procinfo, 'ON_WINDOWS', False), \
                    mock.patch.object(sys, 'platform', 'darwin'), \
                    mock.patch.object(procinfo, 'read_output', return_value=(0, out)):
                return agentproc.folder_of(AGENT)
        for line, expected in (
                ('n/private/var/folders/x1/T/a b', '/private/var/folders/x1/T/a b'),
                ('n/Users/José/repo', '/Users/José/repo'),
                (r'n/Users/Jos\xc3\xa9/repo', '/Users/José/repo'),  # in the C locale
                (r'n/Users/a\\xc3', r'/Users/a\xc3'), ('', None)):  # a backslash; no such process
            with self.subTest(line=line):
                self.assertEqual(folder(f'p{AGENT}\nfcwd\n{line}\n'), expected)

    def test_the_forms_of_ps(self):
        self.assertEqual([agentproc.elapsed(text) for text in (
            '00:07', '02:03:04', '1-02:03:04', '-')], [7, 7384, 93784, None])
        self.assertEqual([agentproc.program(text) for text in (
            '/Users/a b/bin/claude', '-bash', 'C:\\bin\\Codex.EXE', 'claude-helper')],
            ['claude', 'bash', 'codex', 'claude-helper'])

    def test_the_real_table_has_this_process(self):
        now = common.now()
        table = agentproc.process_table(now)
        own = table[os.getpid()]
        self.assertEqual(own.parent, os.getppid())
        self.assertTrue(-agentproc.SLACK_S <= now - agentproc.start_of(own) < DAY)
        if not common.WINDOWS:
            self.assertEqual(os.path.realpath(agentproc.folder_of(own.pid)),
                             os.path.realpath(os.getcwd()))


class Descendants(unittest.TestCase):
    def test_the_processes_below_the_agent_and_no_other_one(self):
        def process(pid, parent, age):
            return agentproc.Process(pid, parent, 'x', None if age is None else CLOCK - age)
        table = {row.pid: row for row in (
            process(RUNNER, 1, DAY), process(AGENT, RUNNER, HOUR), process(CHILD, AGENT, MIN),
            process(104, CHILD, MIN), process(105, AGENT, 30), process(106, RUNNER, 30),
            process(107, AGENT, DAY),  # older: its dead parent had the pid of the agent
            process(108, AGENT, None))}
        self.assertEqual([row.pid for row in agentproc.descendants(table, table[AGENT])],
                         [CHILD, 105, 104])


class Guards(unittest.TestCase):
    def test_a_nested_agent_or_a_late_child_of_codex_is_a_command(self):
        def process(pid, parent, name, age):
            return agentproc.Process(pid, parent, name, None if age is None else CLOCK - age)
        for agent, child, age, expected in (
                ('claude', 'claude', HOUR, True), ('claude', 'codex', HOUR, True),
                ('claude', 'node', MIN, False), ('codex', 'node', None, True),
                ('codex', 'node', MIN, True), ('codex', 'node', HOUR - 5, False)):
            with self.subTest(agent=agent, child=child, age=age), \
                    mock.patch.object(procinfo, 'ON_WINDOWS', False):
                table = {row.pid: row for row in (
                    process(AGENT, RUNNER, agent, HOUR), process(CHILD, AGENT, child, age))}
                self.assertIs(agentproc.runs_command(table, table[AGENT], CLOCK - HOUR),
                              expected)

    @unittest.skipIf(common.WINDOWS, 'Windows has one forced end')
    def test_a_pid_that_another_process_took_gets_no_signal(self):
        for tokens, expected in ((['new start'] * 2, []),
                                 (['old start', 'new start'], [(AGENT, signal.SIGTERM)])):
            sent = []
            with self.subTest(tokens=tokens), \
                    mock.patch.object(hang, 'send', lambda pid, sig: sent.append((pid, sig))), \
                    mock.patch.object(hang, 'GRACE_S', 0), \
                    mock.patch.object(procinfo, 'process_token', side_effect=tokens):
                hang.end_processes({AGENT: 'old start'})
            self.assertEqual(sent, expected)


class Checks(Case):
    """`check_agent` of a supervisor whose runner works since one hour. No process gets a signal."""

    def setUp(self):
        super().setUp()
        self.clock, self.ended = CLOCK, []
        for patch in (mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.dir / 'state')}),
                      mock.patch.object(hang, 'now', lambda: self.clock),
                      mock.patch.object(hang, 'end_processes',
                                        lambda tokens: self.ended.append(list(tokens)))):
            patch.start()
            self.addCleanup(patch.stop)
        sdir = self.dir / 'state/sessions/s1'
        common.make_dirs(sdir / 'inbox')
        common.write_json(sdir / 'session.json', {
            'kind': 'run', 'target': 'p.md', 'repo': str(self.repo), 'argv': ['ralphex', 'p.md'],
            'executor': 'claude', 'max_restarts': 2})
        self.sup = supervisor.Supervisor(sdir)
        self.addCleanup(self.sup.log.close)
        self.sup.proc = mock.Mock(pid=RUNNER)
        self.sup.watch_agent()
        self.sup.quiet_from = CLOCK - HOUR
        self.sup.last_output = CLOCK - 20 * MIN
        self.agent()
        self.transcript(turn('end_turn'), *AFTER)

    def check(self, after=0):
        self.clock += after
        self.sup.check_agent()
        return len(self.ended)

    def test_an_ended_session_ends_the_agent_process_only(self):
        self.process(CHILD, AGENT, 'node', HOUR)
        self.assertEqual(self.check(), 1)
        self.assertEqual(self.ended, [[AGENT]])
        entry, = self.sup.state['restarts']
        self.assertEqual((entry['category'], entry['at']), ('hang', CLOCK))
        event, = [e for e in self.sup.state['events'] if e['kind'] == 'agent-ended']
        self.assertEqual(events.event_line(event),
                         '⚠ The claude process did not exit after its session. Autopilot ended it '
                         '(restart 1 of 2); finished tasks are kept.')
        decision, = common.read_jsonl(self.sup.sdir / 'decisions.jsonl')
        self.assertEqual((decision['text'], decision['reason']), (
            'ended the claude process: it did not exit after its session (restart 1 of 2)',
            'no output and no new transcript entry for 10m (agent_exit_wait)'))

    def test_a_silent_agent_ends_with_each_process_below_it(self):
        self.agent(age=6 * HOUR)
        self.process(CHILD, AGENT, 'bash', 5 * HOUR)
        self.process(104, CHILD, 'pytest', 5 * HOUR)
        self.transcript(turn('tool_use'), age=5 * HOUR, began=6 * HOUR - 2)
        self.sup.quiet_from = CLOCK - 6 * HOUR
        self.sup.last_output = CLOCK - WAIT + MIN
        self.assertEqual(self.check(), 0)  # a long command before `agent_wait`
        self.sup.last_output = CLOCK - WAIT - MIN
        self.assertEqual(self.check(MIN), 1)
        self.assertEqual(self.ended, [[AGENT, CHILD, 104]])
        event = self.sup.state['events'][-1]
        self.assertIn('gave no sign of work. Autopilot ended it and its commands (restart 1 of 2)',
                      events.event_line(event))

    def test_a_pid_that_another_process_took_after_the_look_gets_no_signal(self):
        self.agent(age=6 * HOUR)
        self.transcript(turn('tool_use'), age=5 * HOUR, began=6 * HOUR - 2)
        self.sup.quiet_from = CLOCK - 6 * HOUR
        self.sup.last_output = CLOCK - WAIT - MIN
        look = agentproc.look
        self.process(CHILD, AGENT, 'bash', 5 * HOUR)
        for taken, ended in ((AGENT, []), (CHILD, [[AGENT, CHILD]])):
            with self.subTest(taken=taken):
                def and_then_reused(*args):
                    found = look(*args)
                    self.tokens[taken] = 'a new process'
                    return found
                self.tokens.clear()
                self.sup.next_look, self.ended[:] = 0, []
                with mock.patch.object(agentproc, 'look', and_then_reused):
                    self.check()
                self.assertEqual(self.ended, ended)

    def test_a_pid_that_another_process_took_before_its_token_gets_no_signal(self):
        self.agent(age=6 * HOUR)
        self.transcript(turn('tool_use'), age=5 * HOUR, began=6 * HOUR - 2)
        self.sup.quiet_from = CLOCK - 6 * HOUR
        self.sup.last_output = CLOCK - WAIT - MIN
        for taken, ended in ((AGENT, []), (CHILD, [[AGENT]])):
            with self.subTest(taken=taken):
                self.agent(age=6 * HOUR)
                self.process(CHILD, AGENT, 'bash', 5 * HOUR)

                def reused(pid):  # after the table, the pid is the one of a process elsewhere
                    if pid == taken:
                        self.process(pid, 1, 'bash', 1)
                    return self.token(pid)
                self.sup.next_look, self.ended[:] = 0, []
                with mock.patch.object(procinfo, 'process_token', reused):
                    self.check()
                self.assertEqual(self.ended, ended)

    def test_an_agent_that_works_again_during_the_look_gets_no_signal(self):
        def command():
            self.process(CHILD, AGENT, 'bash', 1)

        def write():
            self.transcript(turn('end_turn'), *AFTER, age=0)

        def replacement():  # the same pid, also below the runner
            self.agent(age=1)

        for change in (command, write, replacement):
            with self.subTest(change=change.__name__):
                self.rows.pop(CHILD, None)
                self.agent()
                self.transcript(turn('end_turn'), *AFTER)
                tables = []

                def answer(argv, env=None):  # the change comes before the second table
                    if '-A' in argv:
                        tables.append(argv)
                        if len(tables) == 2:
                            change()
                    return self.answer(argv, env)

                def token(pid):  # a replacement can also come before the token
                    if change is replacement:
                        change()
                    return self.token(pid)

                self.sup.next_look, self.ended[:] = 0, []
                with mock.patch.object(procinfo, 'read_output', answer), \
                        mock.patch.object(procinfo, 'process_token', token):
                    self.check()
                self.assertEqual((len(tables), self.ended), (2, []))

    def test_new_output_during_the_look_gives_no_signal(self):
        look = agentproc.look

        def and_then_output(*args):
            found = look(*args)
            self.sup.last_output = self.clock  # the output reader is another thread
            return found

        with mock.patch.object(agentproc, 'look', and_then_output):
            self.assertEqual(self.check(), 0)
        self.assertEqual(self.sup.state['restarts'], [])

    def test_a_codex_subagent_that_writes_during_the_look_gets_no_signal(self):
        self.agent(f'codex resume {ID_A}')
        self.rollout(DONE, began=HOUR)
        tables = []

        def answer(argv, env=None):  # the new rollout comes with the second table
            if '-A' in argv:
                tables.append(argv)
                if len(tables) == 2:
                    self.rollout(sid=ID_B, main=ID_A, age=0, began=MIN)
            return self.answer(argv, env)

        with mock.patch.object(procinfo, 'read_output', answer):
            self.assertEqual(self.check(), 0)
        self.assertEqual(len(tables), 2)

    def test_an_agent_that_ends_during_the_look_on_windows_gives_works(self):
        ticks = str(int((CLOCK - HOUR + agentproc.WINDOWS_EPOCH_S) * 1e7))
        table = {pid: agentproc.Process(pid, parent, name, None) for pid, parent, name in (
            (RUNNER, 1, 'ralphex'), (AGENT, RUNNER, 'claude'))}
        with mock.patch.object(procinfo, 'ON_WINDOWS', True), \
                mock.patch.object(agentproc, 'process_table', return_value=table), \
                mock.patch.object(procinfo, 'win_start_time', side_effect=[ticks, ticks, None]), \
                mock.patch.object(procinfo, 'process_token', return_value=None):
            self.assertEqual(self.look(), WORKS)

    def test_a_process_that_lives_on_uses_one_try(self):
        self.assertEqual([self.check(), self.check(MIN)], [1, 2])
        self.assertEqual(len(self.sup.state['restarts']), 1)

    def test_an_agent_that_just_ended_uses_no_try(self):
        with mock.patch.object(procinfo, 'process_token', return_value=None):
            self.assertEqual(self.check(), 0)
        self.assertEqual(self.sup.state['restarts'], [])
        self.assertNotIn('agent-ended', [e['kind'] for e in self.sup.state['events']])

    def test_no_process_is_read_before_all_is_quiet_and_a_look_comes_once_a_minute(self):
        self.sup.last_output = CLOCK - MIN
        self.assertEqual((self.check(), self.calls), (0, []))
        self.sup.last_output = CLOCK - 20 * MIN
        self.transcript(turn('tool_use'), age=MIN)
        self.assertEqual((self.check(MIN), self.calls), (0, []))
        self.transcript(turn('tool_use'))
        self.check(MIN)
        looks = len(self.calls)
        self.assertGreater(looks, 0)
        self.check(5)
        self.assertEqual(len(self.calls), looks)

    def test_an_open_prompt_and_a_limit_wait_stop_the_check(self):
        for key, value in (('waiting', {'id': 1}), ('limit', {'next_retry_at': CLOCK + 30})):
            with self.subTest(wait=key):
                self.clock, self.sup.next_look = CLOCK, 0
                self.sup.quiet_from = CLOCK - HOUR
                self.sup.state[key] = value
                self.assertEqual((self.check(), self.calls), (0, []))
                self.sup.state[key] = None
                self.assertEqual(self.check(MIN), 0)  # the quiet time starts at the end of it
        self.clock, self.sup.quiet_from, self.sup.next_look = CLOCK, CLOCK - HOUR, 0
        self.sup.state['limit'] = {'next_retry_at': CLOCK - HOUR}  # its retry works since then
        self.sup.state['network'] = {'tool': 'claude', 'started': CLOCK - HOUR}
        self.assertEqual(self.check(), 1)

    def test_the_sleep_of_the_machine_does_not_count(self):
        self.sup.agent_checked = CLOCK - 15 * MIN  # 5 minutes quiet, then 15 minutes of sleep
        self.assertEqual(self.check(), 0)
        self.assertEqual(self.sup.slept(CLOCK - HOUR), 15 * MIN)
        self.assertEqual(self.sup.slept(CLOCK - 10 * MIN), 10 * MIN)  # a write in the gap
        self.assertEqual(self.sup.slept(CLOCK), 0)  # a new sign of work
        self.sup.agent_checked = CLOCK  # it is awake: checks come each few seconds
        for _ in range(4):
            self.assertEqual(self.check(MIN), 0)
        self.assertEqual(self.check(MIN), 1)

    def test_a_shorter_agent_wait_than_the_exit_wait_counts(self):
        autopilot_fence.limits(self, agent_wait='5m')
        self.transcript(turn('tool_use'), age=6 * MIN)
        self.sup.last_output = CLOCK - 6 * MIN
        self.assertEqual(self.check(), 1)


class RunnerExit(netcase.WaitCase):
    """The exit of the runner after its agent was ended. The attempts are scripted."""

    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(hang, 'now', lambda: self.clock),
                      mock.patch.object(hang, 'end_processes', lambda tokens: None),
                      mock.patch.object(procinfo, 'process_token', lambda pid: f'start of {pid}')):
            patch.start()
            self.addCleanup(patch.stop)

    def attempt(self, sup):
        sup.watch_agent()
        return super().attempt(sup)

    def hung(self, *later, code=1):
        """An attempt whose agent hangs; then the runner prints the lines `later` and exits."""
        def action(sup):
            sup.buf = '--- task iteration 1 ---\n'
            agent = agentproc.Process(AGENT, RUNNER, 'claude', self.clock, f'start of {AGENT}')
            sup.end_agent(agent, (),
                          'did not exit after its session', 'agent_exit_wait', EXIT_WAIT)
            sup.buf += ''.join(f'{line}\n' for line in later) + netcase.KILLED
        return '', code, action

    def categories(self, sup):
        return [entry['category'] for entry in sup.state['restarts']]

    def test_the_exit_that_follows_uses_no_second_try(self):
        sup = self.session(self.hung('ERROR: no such file'), max_restarts=1)
        sup.run()
        self.assertEqual((sup.state['status'], self.categories(sup)), ('done', ['hang']))
        self.assertEqual(self.kinds(sup), ['agent-ended', 'done'])

    def test_a_later_exit_of_a_runner_that_went_on_counts(self):
        sup = self.session(self.hung('--- task iteration 2 ---'), max_restarts=2)
        sup.run()
        self.assertEqual((sup.state['status'], self.categories(sup)),
                         ('done', ['hang', 'transient']))

    def test_it_does_not_count_for_the_same_error_three_times(self):
        killed = netcase.KILLED
        sup = self.session(killed, self.hung(), self.hung(), killed, max_restarts=5)
        sup.run()
        self.assertEqual(sup.state['status'], 'done')
        self.assertEqual(self.categories(sup), ['transient', 'hang', 'hang', 'transient'])

    def test_a_lost_network_and_a_usage_limit_have_their_own_wait(self):
        self.online = [True]
        cut_off = netcase.CUT_OFF.split('\n', 1)[1]  # with no new section
        for sid, line, kind, tries in ((netcase.A, cut_off, 'network', ['hang']), (
                netcase.B, "You've hit your usage limit", 'limit', ['hang', 'limit'])):
            with self.subTest(wait=kind):
                sup = self.session(self.hung(line), sid=sid, max_restarts=1)
                sup.run()
                self.assertEqual(self.kinds(sup)[:2], ['agent-ended', kind])
                self.assertEqual((sup.state['status'], self.categories(sup)), ('done', tries))

    def test_with_no_try_left_the_runner_exit_ends_the_session(self):
        flow, sid = 'flow-20261224-100000-abcd', netcase.A
        common.write_json(common.flow_dir(flow, create=True) / 'flow.json',
                          {'flow': flow, 'state': 'running'})
        meta = dict(flow=flow, step='3', max_restarts=1)
        sup = self.session(self.hung(), self.hung(), **meta)
        sup.run()
        self.assertEqual((sup.state['status'], len(self.attempts)), ('failed', 2))
        self.assertIn('no restart is left', events.event_line(sup.state['events'][-2]))
        failed = self.event(sup, 'failed')
        self.assertEqual((failed['category'], failed['reason'], failed['error']), (
            'hang', 'restart limit reached (1)', 'the claude process did not exit after its session'))
        note, = retry.problems(flow).values()
        self.assertEqual({key: note[key] for key in ('id', 'state', 'count', 'action')}, {
            'id': f'agent:3:{sid}', 'state': 'open', 'count': 2, 'action': f'AP resume {sid}'})
        self.session(sid=netcase.B, **meta).run()
        note, = retry.problems(flow).values()
        self.assertEqual(note['state'], 'solved')

    def test_with_no_try_left_a_runner_that_goes_on_can_end_the_work(self):
        sup = self.session(self.hung('--- task iteration 2 ---', code=0), max_restarts=0)
        sup.run()
        self.assertEqual((sup.state['status'], self.categories(sup)), ('done', ['hang']))

    def test_a_lost_output_reader_uses_its_own_try_and_skips_no_review(self):
        output, code, hang_it = self.hung('codex: not logged in', code=0)

        def action(sup):
            hang_it(sup)
            sup.state['phase'] = 'external review'
            sup.refused_login = 'codex'  # of an older attempt: a lost reader proves no login
            sup.lost_readers[sup.state['attempt']] = failure.READER_FAILED
        sup = self.session((output, code, action), max_restarts=2)
        sup.run()
        self.assertEqual((sup.state['status'], self.categories(sup)),
                         ('done', ['hang', 'transient']))
        self.assertNotIn('skip_external', sup.state)


class Save(unittest.TestCase):
    def test_a_thread_that_adds_keys_fails_no_save(self):
        sup = SimpleNamespace(sdir=Path(tempfile.mkdtemp()), state_lock=threading.RLock(),
                              state={'model': {'used': {}}, 'steps': [{}]})
        self.addCleanup(shutil.rmtree, sup.sdir, True)
        self.addCleanup(sys.setswitchinterval, sys.getswitchinterval())
        sys.setswitchinterval(1e-5)  # the threads change often: a race comes in each run
        over = threading.Event()

        def add():
            for at in itertools.count():
                if over.is_set():
                    return
                for part in (sup.state, sup.state['model']['used'], sup.state['steps'][0]):
                    part[f'key {at % 500}'] = at
                    part.pop(f'key {(at + 250) % 500}', None)
        adder = threading.Thread(target=add, daemon=True)
        adder.start()
        try:
            for _ in range(100):
                supervisor.Supervisor.save(sup)
        finally:
            over.set()
            adder.join()
        saved = json.loads((sup.sdir / 'state.json').read_text(encoding='utf-8'))
        self.assertTrue(saved['model']['used'] and saved['steps'][0])

    def test_a_change_of_the_state_during_a_save_does_not_fail_it(self):
        state = {}

        class Model(dict):  # a read of its items is the moment of the other thread
            def items(self):
                state['answered_at'] = 1
                return super().items()

        class Steps(list):  # the same for a read of the list
            def __getitem__(self, at):
                state['sent_answer'] = 1
                return super().__getitem__(at)

        state.update(model=Model(name='x'), steps=Steps([Model(name='y')]), status='running')
        sdir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, sdir, True)
        sup = SimpleNamespace(sdir=sdir, state=state, state_lock=threading.RLock())
        supervisor.Supervisor.save(sup)
        saved = json.loads((sdir / 'state.json').read_text(encoding='utf-8'))
        self.assertEqual((saved['model'], saved['steps'], saved['status']),
                         ({'name': 'x'}, [{'name': 'y'}], 'running'))


if __name__ == '__main__':
    unittest.main()

"""An agent process that hangs, with real processes: the supervisor ends it and the run goes on.

A fake runner starts fake agents through a shell, as the real one starts them through agrouter. The
program name of a fake agent is `claude`: a link to the Python interpreter (`agent_program`). Each
test has its own temporary folder and signals only processes that it started.
"""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import textwrap
import unittest
import uuid
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
from autopilot_driver import agentproc, common, procinfo  # noqa: E402
from autopilot_driver.supervisor import hang  # noqa: E402
import test_autopilot_kill as kill  # noqa: E402  (a module import: no test runs twice)
import test_autopilot_resume_kill as resumed  # noqa: E402

# the program of a framework Python of macOS, below `sys.base_prefix`
APP = 'Resources/Python.app/Contents/MacOS/Python'
START = textwrap.dedent('''\
    import json, os, sys
    from pathlib import Path
    sys.path.insert(0, os.environ['AUTOPILOT_DRIVER_DIR'])
    import autopilot_driver.cli  # noqa: F401
    from autopilot_driver import common, sessioncarry
    def started(name, pid=None):
        pid = pid or os.getpid()
        with open(os.environ[name], 'a', encoding='utf-8') as log:
            log.write(json.dumps({'pid': pid, 'token': common.process_token(pid)}) + '\\n')
    ''')
# each task has one agent. What it does is the next line of the file FAKE_WAYS; then it just works
RUNNER = START + textwrap.dedent('''\
    import subprocess, uuid
    args = [arg for arg in sys.argv[1:] if arg != '--no-color']
    if args == ['--version']:
        print('ralphex v1.7.0-windows.4'); sys.exit(0)
    started('FAKE_STARTS')
    plan, ways, n = Path(args[0]), Path(os.environ['FAKE_WAYS']), 0
    while '- [ ] ' in plan.read_text(encoding='utf-8'):
        n += 1
        print('--- task iteration %d ---' % n, flush=True)
        way, _, rest = ways.read_text().partition('\\n')
        ways.write_text(rest)
        code = subprocess.run(['sh', '-c', '"$0" "$@"; exit $?', os.environ['FAKE_AGENT'],
                               os.environ['FAKE_AGENT_CODE'], '--session-id', str(uuid.uuid4()),
                               way or 'works']).returncode
        if way == 'command':  # its session did not end, so the real runner fails
            print('error: runner: task phase: claude execution: claude exited with error: '
                  'exit status %d' % code, flush=True)
            sys.exit(1)
        text = plan.read_text(encoding='utf-8')
        box = text.split('- [ ] ', 1)[1].splitlines()[0]
        plan.write_text(text.replace('- [ ] ', '- [x] ', 1), encoding='utf-8')
        subprocess.run(['git', 'commit', '-qam', 'work: ' + box], check=True)
    ''')
AGENT = START + textwrap.dedent('''\
    import datetime, subprocess, time
    sid, way = sys.argv[-2:]
    if way == 'works':
        sys.exit(0)
    started('FAKE_AGENTS')
    if way == 'command':  # before the transcript: without one, nothing ends this agent
        child = subprocess.Popen(['sh', '-c', 'sleep 300; exit 0'])
        started('FAKE_AGENTS', child.pid)
    folder = Path.home() / '.claude/projects' / sessioncarry.project_name(os.path.realpath('.'))
    folder.mkdir(parents=True, exist_ok=True)
    def entry(kind, **more):
        at = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
        with open(folder / (sid + '.jsonl'), 'a', encoding='utf-8') as log:
            log.write(json.dumps({'type': kind, 'timestamp': at, 'cwd': os.getcwd(), **more}) + '\\n')
    entry('user', message={'role': 'user'})
    if way == 'command':  # it waits for a command that does not end
        entry('assistant', message={'role': 'assistant', 'stop_reason': 'tool_use'})
        child.wait()
    entry('assistant', message={'role': 'assistant', 'stop_reason': 'end_turn'})
    time.sleep(300)  # the session ended, and the process stays
    ''')


def agent_program(base, executable):
    """The program to which the link `claude` of a fake agent leads, for the Python with the prefix
    `base`. The interpreter of a framework Python only starts its app, with the path of the app as
    the program name. So the link leads to the app itself, and `ps` shows the name of the link."""
    app = Path(base, APP)
    return str(app) if app.is_file() else os.path.realpath(executable)


def agent_facts(runner, folders):
    """What the driver sees below the runner process, for the text of a failed wait."""
    table = agentproc.process_table(common.now()) or {}
    lines, level = [f'the processes below the runner {runner}:'], agentproc.below(table, {runner})
    while level:
        lines.extend(f'  {p.pid} {p.parent} {p.name}: {procinfo.process_command(p.pid)}'
                     for p in level)
        level = agentproc.below(table, {p.pid for p in level})
    look = agentproc.look(runner, folders, 0, lambda since: 0, 1, 3, common.now())
    return '\n'.join([*lines, f'agentproc.look: {look}'])


class AgentProgram(unittest.TestCase):
    def test_the_app_of_a_framework_python_comes_before_the_interpreter(self):
        with tempfile.TemporaryDirectory() as base:
            self.assertEqual(agent_program(base, sys.executable), os.path.realpath(sys.executable))
            app = Path(base, APP)
            app.parent.mkdir(parents=True)
            app.touch()
            self.assertEqual(agent_program(base, sys.executable), str(app))


@unittest.skipIf(os.name == 'nt', 'the fake agent is a link to the interpreter')
class HungAgent(resumed.SupervisorKilled):
    def setUp(self):
        super().setUp()
        agent, self.agents = self.dir / 'agent/claude', self.dir / 'agents.jsonl'
        agent.parent.mkdir()
        agent.symlink_to(agent_program(sys.base_prefix, sys.executable))
        code = self.dir / 'agent/code.py'
        code.write_text(AGENT, encoding='utf-8')
        self.ways = self.dir / 'ways'
        self.env.update(
            AUTOPILOT_CLI=str(kill.executable(self.dir / 'runner', RUNNER)),
            FAKE_AGENT=str(agent), FAKE_AGENT_CODE=str(code), FAKE_AGENTS=str(self.agents),
            FAKE_WAYS=str(self.ways), AUTOPILOT_AGENT_EXIT_WAIT_S='1', AUTOPILOT_AGENT_WAIT_S='3')

    def wait(self, ready, what):
        try:
            super().wait(ready, what)
        except self.failureException as error:
            metas = [(folder, common.read_json(folder / 'session.json'))
                     for folder in self.folders()]
            facts = [agent_facts(self.st(folder).get('child_pid'), agentproc.run_folders(meta))
                     for folder, meta in metas if meta]
            raise self.failureException('\n'.join([str(error), *facts])) from None

    def run_with(self, way):
        """The state and the folder of a run whose first agent hangs in this way."""
        self.ways.write_text(f'{way}\n', encoding='utf-8')
        folder = self.run_plan()
        st = self.ends(folder, 'done')
        self.assertEqual(self.commits(), ['init', 'work: a', 'work: b'])
        self.assertEqual([entry['category'] for entry in st['restarts']], ['hang'])
        self.assertEqual(len(self.events(folder, 'agent-ended')), 1)
        self.assertEqual(len(self.decisions('ended the claude process', folder)), 1)
        self.assertEqual(self.events(folder, 'restart'), [])
        hung = [json.loads(line) for line in self.agents.read_text().splitlines()]
        self.wait(lambda: all(self.gone(process) for process in hung), 'each hung process ends')
        return folder, st, hung

    def test_an_agent_that_does_not_exit_after_its_session(self):
        folder, st, _ = self.run_with('stays')
        self.assertIn('did not exit', self.events(folder, 'agent-ended')[0]['what'])
        self.assertEqual((st['attempt'], len(self.starts())), (1, 1))  # the runner stayed

    def test_an_agent_with_a_command_that_hangs(self):
        folder, st, hung = self.run_with('command')
        event, = self.events(folder, 'agent-ended')
        self.assertIn('no sign of work', event['what'])
        self.assertGreaterEqual(event['commands'], 1)
        self.assertEqual(len(hung), 2)  # the agent and its command
        # the runner failed because of its agent: the next one uses no second try
        self.assertEqual((st['attempt'], len(self.starts())), (2, 2))

    def test_a_failed_wait_shows_the_agent(self):
        runner = subprocess.Popen(
            ['sh', '-c', '"$0" "$@"; exit $?', self.env['FAKE_AGENT'], self.env['FAKE_AGENT_CODE'],
             '--session-id', str(uuid.uuid4()), 'stays'], cwd=self.repo, start_new_session=True,
            env={**os.environ, **{name: self.env[name]
                                  for name in ('AUTOPILOT_DRIVER_DIR', 'FAKE_AGENTS')}})
        self.addCleanup(runner.wait)
        self.addCleanup(os.killpg, runner.pid, signal.SIGKILL)
        folder = self.state / 'sessions/20261224-100000-run-0001'
        common.write_json(folder / 'session.json', {
            'kind': 'run', 'target': self.plan, 'repo': str(self.repo), 'argv': []})
        common.write_json(folder / 'state.json', {'child_pid': runner.pid})
        projects = agentproc.project_folders([str(self.repo)])
        self.wait(lambda: any(b'end_turn' in path.read_bytes() for project in projects
                              for path in project.glob('*.jsonl')), 'the session of the agent ends')
        self.WAIT_S = 0
        with self.assertRaises(self.failureException) as failed:
            self.wait(lambda: False, 'the session ends')
        text = str(failed.exception)
        self.assertIn('the session ends: not reached in 0s', text)
        self.assertRegex(text, rf'\n  \d+ {runner.pid} claude: .*/agent/claude .* stays\n')
        self.assertRegex(text, r"\nagentproc\.look: Look\(case='\w+', agent=Process\(.*'claude'")


class EndProcesses(unittest.TestCase):
    def test_a_process_that_ignores_the_first_signal_ends_too(self):
        found = []
        for ignores in (True, False):
            code = 'import signal, time\n' \
                + 'signal.signal(signal.SIGTERM, signal.SIG_IGN)\n' * ignores \
                + 'print("ready", flush=True)\ntime.sleep(300)\n'
            process = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE)
            self.addCleanup(process.stdout.close)
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
            process.stdout.readline()
            found.append(process)
        with mock.patch.object(hang, 'GRACE_S', 0.5):
            hang.end_processes({p.pid: common.process_token(p.pid) for p in found})
        self.assertEqual([process.wait(20) for process in found],
                         [1, 1] if common.WINDOWS else [-signal.SIGKILL, -signal.SIGTERM])


if __name__ == '__main__':
    unittest.main()

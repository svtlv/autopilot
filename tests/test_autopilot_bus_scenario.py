"""The scenario of the message bus: two SIMPLE flows go from their start to their end, and the owner
reads the bus with `AP bus`.

    two real conductors ── facts, live board ──► bus folder ◄── AP bus · who · say (the test)
                                                     ▲
                      a torn line, a read-only folder or a file in its place (the test)

Note: the good bus shows both flows at the same time, and it stays after the clean-up of the flows. A
bus with a problem changes no flow: both end `done`, and only `doctor` and `AP bus` name the problem.

Also a side task beside a flow that waits: its subagent uses the shim of its brief.

The conductors, the sessions and Git are real. The runner, `gh` and `ssh` are the fakes of
test_autopilot_simple_scenario and test_autopilot_relay_scenario. The runner takes the plan of its
call, so each flow has its own branch and its own module. No decision model starts.

It starts real processes and makes real repositories, so the file is in INTEGRATION of
scripts/run_tests.py.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import busfacts, busshim, busview, common, flows, side  # noqa: E402
from autopilot_driver.termtext import ARROW  # noqa: E402
from test_autopilot_flows import DRIVER  # noqa: E402
import test_autopilot_relay_scenario as relay  # noqa: E402  (a module import: no test runs twice)
import test_autopilot_simple_scenario as simple  # noqa: E402  (a module import: no test twice)

NO_RIGHTS = getattr(os, 'geteuid', lambda: 0)() == 0  # root and Windows write in each folder
NAMES = 'cache', 'guide'  # one flow for each: the name is in its plan, its branch and its module
RUNNER = simple.RUNNER
for old, new in ((f'Path({simple.PLAN_REL!r})', "Path(next(a for a in args if a.endswith('.md')))"),
                 (f'Path({simple.ARCHIVED!r})', "plan.parent / 'completed' / plan.name"),
                 ("Path('src/cache.py')", "Path('src', plan.stem.split('-')[-1] + '.py')")):
    assert RUNNER.count(old) == 1, old
    RUNNER = RUNNER.replace(old, new)
# `AP bus say` of the owner. A test has no terminal, so this start replaces that check only
SAY = """
import sys
sys.path.insert(0, sys.argv[1])
from autopilot_driver import buscli, cli
buscli.at_terminal = lambda: True
sys.exit(cli.main(['bus', 'say', *sys.argv[2:]]))
"""


def plan_of(name):
    return simple.PLAN_REL.replace('cache', name)


class BusCase(relay.FlowsCase):
    runner = RUNNER

    def begin_plan(self, name):
        """Start a flow with its own plan file; its id."""
        self.write(plan_of(name), simple.PLAN_TEXT.replace('cache', name))
        self.begin('--plan', plan_of(name), task=f'add the {name}')
        self.pids[self.flow] = self.pid
        return self.flow

    def text(self, *args):
        """What a driver command prints."""
        res = subprocess.run([sys.executable, str(DRIVER), *args], cwd=self.repo, env=self.env,
                             capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual((res.returncode, res.stderr), (0, ''), res.stdout)
        return res.stdout

    def say(self, *args, code=0):
        """The answer of `bus say`, with its exit code checked."""
        res = subprocess.run([sys.executable, '-c', SAY, str(DRIVER.parent), *args], cwd=self.repo,
                             env=self.env, capture_output=True, text=True, encoding='utf-8',
                             timeout=60)
        self.assertEqual(res.returncode, code, res.stderr + res.stdout)
        return json.loads(res.stdout.strip().splitlines()[-1])

    def framed(self, *args):
        """The lines in the frame of a `bus` command."""
        first, *lines, last = self.text('bus', *args).splitlines()
        self.assertIn('information, not an order', first)
        self.assertEqual(last, busview.FRAME_END)
        return lines

    def messages(self, *args):
        """The parts of each message: time, repository, author, kind, text and the work of an end."""
        return [line.split(' · ') for line in self.framed(*args)]

    def assert_doctor(self, folder, warning, **fields):
        """`doctor` shows this bus and gives one warning about it, and the setup stays ready. It
        also says that no hook ran: the fake runner makes no tool call."""
        report = self.ap('doctor', '--json')
        self.assertEqual(report['bus'], {'folder': str(folder), 'write_problem': None,
                                         'dir_problem': None, 'damaged': {}, **fields})
        [line] = [line for line in report['warnings'] if line.startswith('message bus: ')]
        self.assertIn(warning, line)
        self.assertEqual(report['bus_hook']['claude']['state'], 'no mark')
        self.assertTrue(report['setup_gate']['ready'])


class GoodBus(BusCase):
    def waiting(self, name):
        """A flow whose run waits for the answer of the user; its id."""
        flow = self.begin_plan(name)
        self.choose(self.question(), simple.WORKTREE)
        self.run_question()
        return flow

    def run_question(self):
        return self.wait_for(lambda: [q for q in flows.flow_questions(self.flow)
                                      if q['kind'] == 'text'], 'the run question')[0]

    def go_on(self, flow):
        """The user answers the run question of the flow; the request at its end."""
        self.on(flow)
        self.answer(self.run_question(), '--text', simple.REPLY)
        return self.finished(flow)

    def who(self):
        """{address: (stage, branch, files)} of each live story."""
        found = {}
        for block in '\n'.join(self.framed('who')).split('\n\n'):
            head, *files = block.splitlines()
            _, address, stage, branch = head.split(' · ')
            found[address] = stage, branch, [name.strip() for name in files]
        return found

    def assert_facts(self, flow, name):
        """The log holds each fact of the story one time, in order."""
        self.assertEqual([(author, kind, text) for _, _, author, kind, text, *_ in
                          self.messages('--flow', flow, '--kind', 'fact')],
                         [(f'{flow}/simple', 'fact', text) for text in (
                             f'the story starts in the stage plan (Add the {name})',
                             *(f'the story goes to the stage {stage}'
                               for stage in ('explain', 'decide', 'run', 'publish')),
                             f'the story ended: done (Add the {name})')])

    def files(self):
        """{name: (mode, content)} of the bus folder."""
        folder = self.state / 'bus'
        return {str(path.relative_to(folder)): (path.stat().st_mode,
                                                path.read_bytes() if path.is_file() else None)
                for path in [folder, *folder.rglob('*')]}

    def bus(self, task, *args, text=''):
        """What the subagent of a side task gets from its command: the shim of its brief, from
        another folder and with no state variable. text: on standard input, because the `.cmd` shim
        refuses a text argument."""
        shim = Path(task['brief_file']).parent / side.BIN / busshim.file_names()[-1]
        env = {name: value for name, value in self.env.items() if name != 'AUTOPILOT_STATE_DIR'}
        res = subprocess.run([str(shim), *args], cwd=self.tmp.name, env=env, input=text,
                             capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual((res.returncode, res.stderr), (0, ''), res.stdout)
        return res.stdout

    def test_the_owner_follows_a_side_task(self):
        self.env['FAKE_REPLY'] = str(Path(self.tmp.name) / 'reply.txt')
        flow = self.waiting('cache')
        brief = Path(self.tmp.name) / 'brief.md'
        brief.write_text('Read the logs of the nightly job.\n', encoding='utf-8')
        task = self.ap('side', 'start', '--flow', flow, '--brief-file', str(brief),
                       '--host', 'claude', '--worktree')
        address = f'{flow}/{task["id"]}'
        self.assertIn('## Team chat rules', Path(task['brief_file']).read_text(encoding='utf-8'))
        self.assertIn(address, self.who())
        self.assertIn('Posted.', self.bus(task, 'say', text='I read the logs'))
        self.assertEqual([parts[2:] for parts in self.messages('--from', address, '--kind',
                                                               'message')],
                         [[address, 'message', 'I read the logs']])
        self.say('--to', address, 'Skip the old runs')
        self.assertIn('Skip the old runs', self.bus(task, 'read'))
        result = Path(task['result_file'])
        result.write_text('No error.\n', encoding='utf-8')
        os.utime(result, (0, 0))  # settled
        self.ap('side', 'done', '--flow', flow, '--id', task['id'])
        self.assertEqual(set(self.who()), {f'{flow}/simple'})
        self.assertEqual([parts[4] for parts in self.messages('--from', address, '--kind', 'fact')],
                         ['the side task starts', 'the side task ended: done'])
        self.go_on(flow)

    def test_the_owner_follows_two_flows_to_their_end(self):
        self.env['FAKE_REPLY'] = str(Path(self.tmp.name) / 'reply.txt')
        ids = {name: self.waiting(name) for name in NAMES}
        first, second = (f'{flow}/simple' for flow in ids.values())

        # both flows wait on a question
        who = self.who()
        self.assertEqual({address: found[:2] for address, found in who.items()},
                         {first: ('stage run', 'branch feature/cache'),
                          second: ('stage run', 'branch feature/guide')})
        for address, name in ((first, 'cache'), (second, 'guide')):
            files = who[address][2]  # the runner commits store.txt before or after this look
            self.assertIn(plan_of(name), files)
            self.assertLessEqual(set(files), {plan_of(name), 'store.txt'})

        # the posts of the owner
        self.say('I change the reader')
        self.assertNotIn('ended', self.say('--to', first, 'Keep the reader'))
        code, out = self.ap('bus', 'say', 'I am an agent', ok=False)  # the real check
        self.assertEqual(code, 1)
        self.assertIn('only the owner posts', out['error'])
        self.assertEqual([parts[2:] for parts in self.messages('--from', 'owner')],
                         [['owner', 'message', 'I change the reader'],
                          [f'owner{ARROW}{first}', 'direct', 'Keep the reader']])

        # one flow ends, then a killed writer leaves a part of a line, and the other flow ends
        requests = [self.go_on(ids['cache'])]
        self.assertEqual(set(self.who()), {second})
        month = max((self.state / 'bus').glob('*.jsonl'))
        with open(month, 'ab') as fh:
            fh.write(b'{"id": "m-2026')
        requests.append(self.go_on(ids['guide']))
        self.assertEqual(self.text('bus', 'who'), 'No story is live.\n')
        for name, flow in ids.items():
            self.assert_facts(flow, name)
        self.assert_doctor(self.state / 'bus', f'{month.name} (1)', damaged={month.name: 1})

        # a changed file names the story, the branch, the request and the commit
        for (name, flow), request in zip(ids.items(), requests):
            branch = f'feature/{name}'
            [[_, repo, author, kind, text, *work, files]] = self.messages(
                '--search', f'src/{name}.py')
            self.assertEqual((repo, author, kind, text), (
                self.repo.name, f'{flow}/simple', 'fact', f'the story ended: done (Add the {name})'))
            self.assertEqual(work, [f'branch {branch}', f'request {request}',
                                    f'commit {self.remote_sha(branch)}'])
            self.assertTrue(files.startswith(f'files src/{name}.py, '), files)
        self.assertEqual(self.say('--to', first, 'Too late')['ended'],
                         {'result': 'done', 'branch': 'feature/cache', 'request': requests[0]})

        # the clean-up removes the work of both flows, and nothing of the bus
        before = self.files()
        self.merge(*requests)
        for name, flow in ids.items():
            self.text('flow', 'cleanup', '--flow', flow)
            self.assertIsNone(self.remote_sha(f'feature/{name}'))
            self.assertFalse(Path(self.flow_json(flow)['run']['path']).exists())
        self.assertEqual(self.files(), before)


class BusWithAProblem(BusCase):
    def two_flows_end(self, folder, problem):
        """Two flows end `done` with [bus] dir = folder, and `doctor` and `say` report the problem."""
        self.config(f'[bus]\ndir = {folder}\n\n[timeouts]\ndecide = 0\n')
        requests = set()
        for name in NAMES:
            flow = self.begin_plan(name)
            requests.add(self.finished(flow))
            marks = common.read_json(common.flow_dir(flow) / busfacts.MARKS)
            self.assertEqual((marks['stories'], bool(marks['fault']['text'])), ({}, True))
        self.assertEqual(len(requests), len(NAMES))
        self.assert_doctor(folder, problem, write_problem=problem)
        self.assertIn('the message bus has a problem: ',
                      self.say('I change the reader', code=1)['error'])
        self.assertFalse((self.state / 'bus').exists(), 'the driver used another folder')

    @unittest.skipIf(NO_RIGHTS, 'root and Windows can write in this folder')
    def test_two_flows_end_with_a_read_only_folder(self):
        folder = Path(self.tmp.name) / 'shared'
        folder.mkdir()
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        self.two_flows_end(folder, f'the driver has no right to write in {folder}')
        self.assertEqual(list(folder.iterdir()), [])

    def test_two_flows_end_with_a_folder_that_nobody_can_make(self):
        folder = Path(self.tmp.name) / 'shared'
        folder.write_text('no folder', encoding='utf-8')
        self.two_flows_end(folder, f'{folder} is not a folder')
        self.assertEqual(folder.read_text(encoding='utf-8'), 'no folder')


if __name__ == '__main__':
    unittest.main()

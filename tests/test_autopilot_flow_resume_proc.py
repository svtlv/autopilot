"""`flow pause` and `flow stop` with real processes: a real supervisor and the fake runner.

A pause stops a runner after its current task, or at once when it waits at a prompt. The session
keeps what it waited on, and no pause or stop of a flow leaves the mark of a stop of the owner.
`flow resume` (in a child process, with no conductor) starts each of these sessions again, and a
question of a paused runner keeps its id and gets its answer.
"""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
import autopilot_ready  # noqa: E402
from autopilot_driver import common, guard  # noqa: E402
import test_autopilot_kill as kill  # noqa: E402  (a module import: no test runs twice)
import test_autopilot_resume_kill as harness  # noqa: E402  (a module import: no test runs twice)

# `AP flow resume` with no conductor and no watchdog. It is a child of its own, so the supervisor
# that it starts is no child of the test and its pid is gone at its end
RESUME = """import sys
sys.path.insert(0, sys.argv[1])
from autopilot_driver import cli, conductlaunch, watchdogjob
conductlaunch.start = lambda flow, by: {'method': 'popen', 'pid': 1}
watchdogjob.session_start = lambda folder: None
cli.main(['flow', 'resume', '--flow', sys.argv[2]])
"""


class PausedFlow(harness.SupervisorKilled):
    """The repository and the fake runner of the killed supervisor, with a flow and no
    conductor."""

    def flow_of_one_story(self):
        flow = self.cli('flow', 'start', '--task', 'add caching')['flow']
        autopilot_ready.record_kind(self.state, flow)  # no conductor: the test runs the session
        return flow

    def flow_state(self, flow):
        return self.cli('flow', 'status', '--flow', flow)['state']

    def paused(self, flow, folder):
        """The state of the session after its pause: the flow is paused then."""
        st = self.ends(folder, 'stopped')
        self.assertTrue(st['paused'])
        self.wait(lambda: self.flow_state(flow) == 'paused', 'the flow is paused')
        self.assertTrue(all(self.gone(s) for s in self.starts()))
        self.assertFalse(guard.owner_stopped(folder))
        return st

    def ask(self, flow, folder, prompt):
        """The worker sends the open prompt of the session to the question queue."""
        return self.cli('question', 'add', '--flow', flow, '--from', 'worker-1', '--question',
                        'Which cache backend?', '--recommend', '1', '--reason', 'it is fast',
                        '--decision', 'question', '--session', folder.name,
                        '--prompt', str(prompt['id']))['qid']

    def question(self, flow):
        [path] = (self.state / 'flows' / flow / 'questions').glob('q*.json')
        return common.read_json(path)

    def resume_flow(self, flow):
        """`flow resume` with no conductor: the folder of each session that goes on."""
        script = self.dir / 'resume.py'
        script.write_text(RESUME, encoding='utf-8')
        res = kill.run_cli([str(ROOT / 'cli'), flow], self.state, cwd=self.repo, env=self.env,
                           program=script, timeout=self.CLI_S)
        self.assertEqual(res.returncode, 0, kill.explain(res))
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out['refused_sessions'], [])
        return [self.state / 'sessions' / r['new'] for r in out['resumed_sessions']]

    def test_a_pause_during_a_task_stops_after_the_task(self):
        flow = self.flow_of_one_story()
        folder = self.start('run', '--plan', self.plan, '--flow', flow)
        self.at_task(folder, 1)
        self.cli('flow', 'pause', '--flow', flow, '--reason', 'lunch')
        self.at(folder, 'stop-queued')
        self.assertEqual(self.st(folder)['stop_after'], 'pause')
        self.assertEqual(self.flow_state(flow), 'pausing')  # the task goes on
        self.open('a')
        st = self.paused(flow, folder)
        self.assertEqual(st['stopped_after'], 'Task 1/2')
        self.assertEqual(self.events(folder, 'stopped')[0]['paused'], True)
        self.assertEqual(self.decisions('pause after the current task', folder),
                         ['pause after the current task'])
        self.assertEqual(self.decisions('stop after', folder), [])  # no batch takes it for a user

    def test_a_pause_at_a_prompt_stops_at_once_and_keeps_the_question(self):
        flow = self.flow_of_one_story()
        folder = self.start('plan', '--desc', 'add caching', '--flow', flow)
        prompt = self.prompt(folder)
        qid = self.ask(flow, folder, prompt)
        self.cli('flow', 'pause', '--flow', flow)
        st = self.paused(flow, folder)
        held = st['held_prompt']
        self.assertEqual({k: held[k] for k in ('id', 'kind', 'question', 'options')},
                         {k: prompt[k] for k in ('id', 'kind', 'question', 'options')})
        self.assertEqual(st['stopped_after'], 'the pause')
        q = self.question(flow)
        self.assertEqual((q['qid'], q['state'], q['session']), (qid, 'open', folder.name))

    def test_flow_stop_leaves_no_owner_mark(self):
        flow = self.flow_of_one_story()
        folder = self.start('run', '--plan', self.plan, '--flow', flow)
        self.at_task(folder, 1)
        self.cli('flow', 'stop', '--flow', flow)
        self.ends(folder, 'stopped')
        self.assertFalse(guard.owner_stopped(folder))

    def test_an_answer_during_a_pause_reaches_the_resumed_runner(self):
        flow = self.flow_of_one_story()
        old = self.start('plan', '--desc', 'add caching', '--flow', flow)
        qid = self.ask(flow, old, self.prompt(old))
        self.cli('flow', 'pause', '--flow', flow)
        self.paused(flow, old)
        self.cli('question', 'answer', qid, '--choice', '2', '--by', 'user')
        [new] = self.resume_flow(flow)
        self.assertEqual(self.at(new, 'restored')['session'], old.name)
        self.at(new, 'answered')
        self.wait(lambda: (self.st(new).get('waiting') or {}).get('kind') == 'draft', 'the draft')
        q = self.question(flow)
        self.assertEqual((q['qid'], q['state'], q['session']), (qid, 'answered', new.name))
        log = (new / 'output.log').read_text(encoding='utf-8')
        self.assertEqual(log.count('ANSWER: In-memory, local'), 1)

    def stopped_flow(self, flow, folder):
        self.cli('flow', 'stop', '--flow', flow)
        self.ends(folder, 'stopped')
        self.wait(lambda: self.flow_state(flow) == 'stopped', 'the flow is stopped')

    def test_flow_resume_runs_the_session_of_a_stop_in_a_task_and_in_a_review_again(self):
        flow = self.flow_of_one_story()
        first = self.start('run', '--plan', self.plan, '--flow', flow)
        self.at_task(first, 1)
        self.stopped_flow(flow, first)
        [second] = self.resume_flow(flow)
        self.open('a', 'b')
        self.at(second, 'phase-start', section=harness.REVIEWS[0])
        self.stopped_flow(flow, second)
        [third] = self.resume_flow(flow)
        self.open(*harness.REVIEWS)
        self.ends(third, 'done')
        starts = self.starts()
        self.assertEqual(len(starts), 3)
        self.assertEqual({(tuple(s['argv']), s['cwd']) for s in starts},
                         {(tuple(starts[0]['argv']), starts[0]['cwd'])})

    def test_a_stop_of_the_owner_marks_the_session(self):
        folder = self.start('run', '--plan', self.plan)
        self.at_task(folder, 1)
        self.cli('stop', folder.name, '--after-task')
        self.assertTrue(guard.owner_stopped(folder))
        self.cli('stop', folder.name, '--cancel')
        self.assertFalse(guard.owner_stopped(folder))
        self.cli('stop', folder.name, '--by', 'agent')
        self.ends(folder, 'stopped')
        self.assertFalse(guard.owner_stopped(folder))
        self.cli('stop', folder.name)
        self.assertTrue(guard.owner_stopped(folder))


if __name__ == '__main__':
    unittest.main()

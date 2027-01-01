"""The hook of the team chat with the supervisor: the real `plugin/hooks/bus.sh` on a real outbox.

The test makes each pass of the bus itself (`Case` of `test_autopilot_bus_agents`), and each hook call
is a real shell with the environment that the supervisor gives a run or a decision model.
"""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from test_autopilot_bus_agents import Case, ME, PEER  # noqa: E402
from test_plugin_calls_cli import BASH  # noqa: E402
from autopilot_driver import busagent, common  # noqa: E402

PLUGIN = TESTS.parent / 'plugin'
HOOK = PLUGIN / 'hooks/bus.sh'


class Marks(Case):
    def saved(self):
        """`hook_marks` of state.json."""
        return common.read_json(self.sup.sdir / 'state.json')['hook_marks']


@unittest.skipUnless(BASH, 'no working bash')
class TheRealHook(Marks):
    def hook(self, env, data):
        """What one call of `bus.sh` prints."""
        env = {**env, 'CLAUDE_PLUGIN_ROOT': str(PLUGIN)}
        env.pop('PLUGIN_ROOT', None)
        done = subprocess.run([BASH, HOOK.as_posix()], input=json.dumps(data), env=env,
                              cwd=str(self.dir), capture_output=True, text=True, encoding='utf-8',
                              timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        return done.stdout

    def show_one_time(self, env, to, host, data):
        self.assertEqual(self.sup.state['hook_marks'], [])
        self.box = Path(env['AUTOPILOT_BUS_DIR'])  # `new` reads the outbox of this session
        self.direct('ask one', author='owner', to=to)
        self.one_pass()
        text = json.loads(self.hook(env, data))['hookSpecificOutput']['additionalContext']
        self.assertIn('ask one', text)
        self.assertEqual(self.hook(env, data), '')
        self.one_pass()
        self.assertEqual(self.saved(), [host])
        self.assertIsNone(self.new())  # the hidden file of the hook took it: it was shown
        self.direct('ask two', author='owner', to=to)
        self.one_pass()
        self.assertEqual(self.new(), ['ask two'])

    def test_an_agent_of_a_run_gets_a_message_one_time(self):
        self.show_one_time(self.env, ME, 'claude', {'tool_name': 'Bash'})

    def test_a_decision_model_gets_a_message_one_time(self):
        self.sup = self.supervisor('2', kind='decide', story='2')
        self.sup.meta.pop('step')  # a decide session records no step
        env = self.sup.decide_env()
        self.show_one_time(env, PEER, 'codex', {'tool_name': 'Bash', 'turn_id': 't1'})


class TheList(Marks):
    def test_the_last_pass_adds_a_mark_to_the_list_that_is_there(self):
        self.sup = self.supervisor('2')
        self.sup.state['hook_marks'] = ['claude']
        box = Path(self.sup.runner_env()['AUTOPILOT_BUS_DIR'])
        self.assertEqual(self.sup.state['hook_marks'], ['claude'])
        for host in ('claude', 'codex'):
            (box / f'hook-{host}').touch()
        self.sup.close_bus()
        self.assertEqual(self.saved(), ['claude', 'codex'])

    def test_a_fault_of_the_chat_log_does_not_hide_a_mark(self):
        self.sup = self.supervisor('2')
        with mock.patch.object(busagent.Agent, 'of_session', side_effect=OSError('no log')):
            box = Path(self.sup.runner_env()['AUTOPILOT_BUS_DIR'])
            (box / 'hook-claude').touch()
            self.sup.close_bus()
        self.assertEqual(self.saved(), ['claude'])


if __name__ == '__main__':
    unittest.main()

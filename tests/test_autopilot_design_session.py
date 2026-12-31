"""Story 2 of the design step: the design sessions of the runner and the model key design_model.
Story 3: the reference text of the design session."""
from pathlib import Path
import sys
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import (  # noqa: E402
    capabilities, common, designsession, plancmd, sessions)


class CodexFallbackArgs(unittest.TestCase):
    def test_the_fallback_resets_design_model_with_the_other_phase_models(self):
        args = capabilities.codex_fallback_args(
            ['--design-model', 'opus', '--plan-model=x', '--keep', '--codex'])
        self.assertEqual(args, ['--keep', '--codex', '--plan-model=:', '--design-model=:',
                                '--task-model=:', '--review-model=:'])


class DesignPrompt(unittest.TestCase):
    """The task that the runner gets from `design create` and from the conductor."""

    def start(self, desc, **options):
        """The arguments of the session start."""
        started = []

        def start_session(kind, target, *args, **kwargs):
            started.append((kind, target, kwargs))
            return {'session': 's1'}
        with unittest.mock.patch.multiple(
                designsession, refuse_launch=lambda flow: None,
                require_setup=lambda flow, args: None, start_session=start_session), \
                unittest.mock.patch.object(common, 'git_root', lambda: str(ROOT)):
            self.assertEqual(designsession.start_create('flow-1', desc, **options), 's1')
        [found] = started
        return found

    def test_the_prompt_asks_for_the_parts_of_the_owner_after_the_task(self):
        for options in ({}, {'no_context': True}):
            with self.subTest(options=options):
                kind, target, kwargs = self.start('add a cache', **options)
                self.assertEqual((kind, target, kwargs['extra']['mode']),
                                 ('plan', 'add a cache', 'design'))
                self.assertTrue(kwargs['prompt'].startswith('add a cache '))
                self.assertTrue(kwargs['prompt'].endswith(' ' + designsession.OWNER_PARTS))
                self.assertNotIn('\n', kwargs['prompt'])
                self.assertNotIn(plancmd.OWNER_PARTS, kwargs['prompt'])  # an epic is no plan


class PlanPrompt(unittest.TestCase):
    """The task that the runner gets from `plan` and from the conductor."""

    def test_the_prompt_asks_for_the_parts_of_the_owner_after_the_task(self):
        started = []

        def start_session(kind, target, *args, **kwargs):
            started.append((kind, target, kwargs['prompt']))
            return {'session': 's1'}
        for options in ({}, {'no_context': True}, {'block': 'Change c1: use Redis.'}):
            with self.subTest(options=options), unittest.mock.patch.multiple(
                    sessions, refuse_launch=lambda flow: None,
                    require_setup=lambda flow, args: None, start_session=start_session), \
                    unittest.mock.patch.object(common, 'git_root', lambda: str(ROOT)):
                sid = plancmd.start_plan(None, None, desc='add a cache', **options)
                self.assertEqual(sid, 's1')
                kind, target, prompt = started.pop()
                self.assertEqual((kind, target), ('plan', 'add a cache'))
                self.assertTrue(prompt.startswith('add a cache '))
                self.assertIn(options.get('block', ''), prompt)
                self.assertTrue(prompt.endswith(' ' + plancmd.OWNER_PARTS))
                self.assertNotIn('\n', prompt)


if __name__ == '__main__':
    unittest.main()

"""The table of the fixed models (`data/fixed-models.json`) and the two choices of `setupmodels`."""
import copy
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import (  # noqa: E402
    capabilities, patterns, resources, setupmodels, templates)

# the efforts that Ralphex accepts for a phase spec of each executor (Codex drops a phase `max`)
EFFORTS = {'claude': {'low', 'medium', 'high', 'max'}, 'codex': {'low', 'medium', 'high'}}


def good():
    return json.loads(resources.read_text(setupmodels.FILE))


class Table(unittest.TestCase):

    def test_each_phase_has_an_effort_that_ralphex_accepts(self):
        for executor in setupmodels.EXECUTORS:
            row = setupmodels.for_executor(executor)
            for key, spec in list(row['phases'].items()) + [('decision', row['decision'])]:
                with self.subTest(executor=executor, key=key):
                    _, effort = setupmodels.split_spec(spec)
                    self.assertIn(effort, EFFORTS[executor])

    def test_a_config_with_the_table_values_has_no_spec_problem(self):
        for executor in setupmodels.EXECUTORS:
            row = setupmodels.for_executor(executor)
            cfg = dict(row['phases'], **row['review'])
            with self.subTest(executor=executor):
                self.assertEqual(capabilities.spec_problems(executor, cfg), [])

    def test_the_template_shows_the_models_that_setup_writes(self):
        for executor in setupmodels.EXECUTORS:
            self.assertIn(f"# {executor}_model = {setupmodels.for_executor(executor)['decision']}\n",
                          templates.autopilot_template())

    def test_a_table_with_a_wrong_family_name_fails_to_load(self):
        for executor, key, bad in (('claude', 'plan_model', 'gpt-6.2-sol:high'),
                                   ('codex', 'task_model', 'opus:medium'),
                                   ('codex', 'decision', 'sonnet:medium')):
            data = good()
            if key == 'decision':
                data[executor][key] = bad
            else:
                data[executor]['phases'][key] = bad
            with self.subTest(executor=executor, key=key), \
                    mock.patch.object(resources, 'read_text', return_value=json.dumps(data)):
                with self.assertRaises(setupmodels.ModelTableError) as ctx:
                    setupmodels.table()
                self.assertIn(bad, str(ctx.exception))
                self.assertIn(executor, str(ctx.exception))

    def test_a_bad_codex_review_name_fails_to_load(self):
        data = good()
        data['claude']['review']['codex_model'] = 'opus'
        with mock.patch.object(resources, 'read_text', return_value=json.dumps(data)):
            with self.assertRaises(setupmodels.ModelTableError):
                setupmodels.table()

    def test_a_missing_file_a_bad_json_and_a_missing_key_fail_clearly(self):
        with mock.patch.object(resources, 'read_text', side_effect=FileNotFoundError('x')):
            with self.assertRaisesRegex(setupmodels.ModelTableError, 'missing'):
                setupmodels.table()
        with mock.patch.object(resources, 'read_text', return_value='{'):
            with self.assertRaisesRegex(setupmodels.ModelTableError, 'JSON'):
                setupmodels.table()
        data = copy.deepcopy(good())
        del data['codex']['phases']['review_model']
        with mock.patch.object(resources, 'read_text', return_value=json.dumps(data)):
            with self.assertRaisesRegex(setupmodels.ModelTableError, 'phase keys'):
                setupmodels.table()
        with self.assertRaises(setupmodels.ModelTableError):
            setupmodels.for_executor('other')


class Choices(unittest.TestCase):

    def test_the_labels_name_both_choices_and_one_is_recommended(self):
        self.assertEqual(setupmodels.CHOICES, ('agrouter', 'fixed'))
        self.assertIn('recommended', setupmodels.LABELS['agrouter'])
        self.assertNotIn('recommended', setupmodels.LABELS['fixed'])
        for name in setupmodels.CHOICES:
            text = (setupmodels.LABELS[name] + ' ' + setupmodels.NEEDS[name]).lower()
            with self.subTest(name=name):
                self.assertNotIn('advanced', text)
                self.assertNotIn('opt-in', text)

    def test_split_spec_and_belongs(self):
        self.assertEqual(setupmodels.split_spec('opus:high'), ('opus', 'high'))
        self.assertEqual(setupmodels.split_spec(' sonnet '), ('sonnet', ''))
        self.assertEqual(setupmodels.split_spec(':'), ('', ''))
        self.assertTrue(setupmodels.belongs('claude', ':'))  # the router chooses
        self.assertTrue(setupmodels.belongs('codex', 'gpt-6.2-sol'))
        self.assertFalse(setupmodels.belongs('claude', 'o3:high'))

    def test_the_module_imports_only_resources_and_patterns(self):
        text = (ROOT / 'cli/autopilot_driver/setupmodels.py').read_text(encoding='utf-8')
        self.assertIn('from . import patterns, resources', text)
        self.assertEqual(text.count('from . import'), 1)
        self.assertIs(setupmodels.patterns, patterns)


if __name__ == '__main__':
    unittest.main()

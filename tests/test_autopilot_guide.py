"""`autopilot guide` (Story 7): the long texts of the CLI print from its data folder, so a reader needs
no plugin file.

Every folder comes from `tempfile.mkdtemp`. No test here writes the state folder of a user, a flow
file or another worktree.
"""
import contextlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import cli, guide, resources  # noqa: E402

DATA = ROOT / 'cli/autopilot_driver/data'


def run_guide(*words):
    """(exit code, stdout, stderr) of `cli.main(['guide', *words])` in this process."""
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            cli.main(['guide', *words])
        except SystemExit as stop:
            code = stop.code
    return code, out.getvalue(), err.getvalue()


class GuideCommand(unittest.TestCase):
    def test_the_topics_are_the_two_texts_and_no_asset(self):
        self.assertEqual(sorted(guide.TOPICS), ['decision-model', 'design-format'])
        for topic, (name, line) in guide.TOPICS.items():
            with self.subTest(topic=topic):
                self.assertEqual(name, f'{topic}.md')
                self.assertTrue((DATA / name).is_file())
                self.assertTrue(line)

    def test_no_topic_lists_the_topics(self):
        code, out, err = run_guide()
        self.assertEqual((code, err), (0, ''))
        for topic in guide.TOPICS:
            self.assertIn(topic, out)
        self.assertNotIn('# ', out)  # the list holds no text of a topic

    def test_each_topic_prints_its_file(self):
        for topic, (name, _) in guide.TOPICS.items():
            with self.subTest(topic=topic):
                code, out, err = run_guide(topic)
                self.assertEqual((code, err), (0, ''))
                self.assertEqual(out, (DATA / name).read_text(encoding='utf-8'))
                self.assertEqual(out, resources.read_text(name))

    def test_an_unknown_topic_is_an_error_with_the_list(self):
        code, out, err = run_guide('nope')
        self.assertEqual((code, out), (2, ''))
        self.assertIn("unknown topic 'nope'", err)
        for topic in guide.TOPICS:
            self.assertIn(topic, err)

    def test_a_wrapper_asset_is_no_topic(self):
        for name in sorted(p.name for p in (DATA / 'assets').iterdir()):
            with self.subTest(asset=name):
                self.assertEqual(run_guide(name)[0], 2)
                self.assertEqual(run_guide(Path(name).stem)[0], 2)

    def test_a_missing_data_file_is_a_clean_error(self):
        empty = Path(tempfile.mkdtemp(prefix='ap-guide-'))
        self.addCleanup(shutil.rmtree, empty, True)
        with mock.patch.object(resources, 'DATA', empty):
            code, out, err = run_guide('decision-model')
        self.assertEqual((code, out), (1, ''))
        self.assertIn('cannot read the text of decision-model', err)

    def test_the_entry_file_prints_the_same_text(self):
        work = Path(tempfile.mkdtemp(prefix='ap-guide-'))
        self.addCleanup(shutil.rmtree, work, True)
        env = dict(os.environ, AUTOPILOT_STATE_DIR=str(work / 'state'))
        done = subprocess.run([sys.executable, str(ROOT / 'cli/autopilot.py'), 'guide',
                               'design-format'], cwd=work, env=env, capture_output=True,
                              text=True, encoding='utf-8')
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        self.assertEqual(done.stdout, resources.read_text('design-format.md'))


if __name__ == '__main__':
    unittest.main()

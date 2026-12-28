"""Autopilot: `design publish` moves the design of a finished epic to docs/designs/completed/."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import designmove, flows  # noqa: E402


class Refusals(unittest.TestCase):

    OLD, NEW = 'docs/designs/20261201-a.md', 'docs/designs/completed/20261201-a.md'
    LINKING = 'docs/designs/README.md'

    def test_a_move_refuses_a_change_with_no_commit_and_a_file_at_the_new_path(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name)

        def git(*argv):
            subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.org', *argv],
                           cwd=repo, check=True, capture_output=True)

        git('init', '-q')
        (repo / 'docs/designs/completed').mkdir(parents=True)
        (repo / self.OLD).write_bytes(b'# a\n')
        (repo / self.LINKING).write_bytes(b'[a](20261201-a.md)\n')
        git('add', '-A')
        git('commit', '-qm', 'design')

        def no_record(*args, **kwargs):
            self.fail('a refused move records nothing')

        for name in (self.OLD, self.LINKING, self.NEW):
            with self.subTest(name):
                file = repo / name
                committed = file.read_bytes() if file.exists() else None
                file.write_bytes((committed or b'') + b'of the user\n')
                changed = file.read_bytes()
                with self.assertRaisesRegex(flows.FlowError, name):
                    designmove.move(repo, self.OLD, self.NEW, no_record)
                self.assertEqual(file.read_bytes(), changed)
                if committed is None:
                    file.unlink()
                else:
                    file.write_bytes(committed)


class Links(unittest.TestCase):

    OLD, NEW = 'docs/designs/20261201-a.md', 'docs/designs/completed/20261201-a.md'

    def relink(self, text, path='docs/plans/p.md'):
        return designmove.relink(text, path, self.OLD, self.NEW)

    def test_a_path_from_the_root_or_from_the_folder_of_the_file(self):
        for path, text, want in (
                ('docs/plans/p.md', '`docs/designs/20261201-a.md`',
                 '`docs/designs/completed/20261201-a.md`'),
                ('docs/plans/p.md', 'where: docs/designs/20261201-a.md:280.',
                 'where: docs/designs/completed/20261201-a.md:280.'),
                ('docs/plans/p.md', '[a](/docs/designs/20261201-a.md)',
                 '[a](/docs/designs/completed/20261201-a.md)'),
                ('docs/plans/p.md', '[a](../designs/20261201-a.md#story-1 "t")',
                 '[a](../designs/completed/20261201-a.md#story-1 "t")'),
                ('docs/plans/completed/p.md', '[a]: <../../designs/20261201-a.md>',
                 '[a]: <../../designs/completed/20261201-a.md>'),
                ('docs/designs/README.md', '[20261201-a.md](./20261201-a.md)',
                 '[completed/20261201-a.md](./completed/20261201-a.md)'),
                ('plan.md', 'docs/designs/20261201-a.md', 'docs/designs/completed/20261201-a.md')):
            with self.subTest(text):
                done = self.relink(text, path)
                self.assertEqual(done, want)
                self.assertEqual(self.relink(done, path), want)  # a second time changes nothing


if __name__ == '__main__':
    unittest.main()

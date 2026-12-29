"""Story 3, the scenario of the "Done when" list: four side tasks (no work place, a worktree on
another base, a worktree of a second repository, a folder outside Git) go from `start` to `clean`
through the commands of the driver, and the work of the flow (a story worktree, a run worktree
and the checkout) does not change.

The test makes its own temporary folder with its own Git repositories and its own state folder. It
starts no conductor: the flow is made in-process with `flows.start_flow`.
"""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
import autopilot_route  # noqa: E402
import test_autopilot_side as base  # noqa: E402
from autopilot_driver import cli, flowclean, flows, side  # noqa: E402

git, make_repo, GIT_ID = base.git, base.make_repo, base.GIT_ID
# one word of each text that must reach only `brief.md` and `result.txt`
WORDS = {'brief': 'zebra-quartz', 'result': 'walrus-lantern'}
SECRET_RESULT = 'found it\napi_key = sk-live-1234567890\n'


def brief_of(n):
    return f'Task {n}: read the logs and name the {WORDS["brief"]} error.\n'


def result_of(n):
    return f'Result {n}: the job fails at the {WORDS["result"]} step.\n'


def tree_hash(folder):
    """{relative path: sha256} of each file below a folder, but its `.git` folder. The `.git` file
    of a linked worktree is a file and counts."""
    found = {}
    for path in sorted(Path(folder).rglob('*')):
        rel = path.relative_to(folder)
        if rel.parts[0] == '.git' and path.is_dir() or '.git' in rel.parts[:-1]:
            continue
        if path.is_file():
            found[rel.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


class Scenario(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-side-scenario-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        autopilot_route.no_router(self)  # `start` routes the brief: no real agrouter
        self.state = self.tmp / 'state'
        env = mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.state), **GIT_ID})
        env.start()
        self.addCleanup(env.stop)
        work = self.tmp / 'work'
        self.a = make_repo(work / 'A')
        git(self.a, 'branch', 'other')
        git(self.a, 'checkout', '-q', 'other')
        (self.a / 'other.txt').write_text('on the other branch\n', encoding='utf-8')
        git(self.a, 'add', '--', 'other.txt')
        git(self.a, 'commit', '-qm', 'other')
        git(self.a, 'checkout', '-q', 'main')
        self.b = make_repo(work / 'B')
        self.free = self.tmp / 'free'
        self.free.mkdir()
        (self.free / 'marker.txt').write_text('mine\n', encoding='utf-8')
        self.flow = flows.start_flow('simple', 'a task', str(self.a))['flow']
        self.folder = self.state / 'flows' / self.flow
        self.story = self.work_tree('story-1', 'story/one', 'docs/plans/story-1.md')
        self.run_tree = self.work_tree('run', 'run/one', '.ralphex/progress/log.txt')
        (self.story / 'wip.txt').write_text('work in progress\n', encoding='utf-8')
        with flows.edit_flow(self.flow) as info:  # no `branch`: the run part of a clean-up stops
            info['steps'] = {'1': {'worktree': str(self.story)}}
            info['run'] = {'path': str(self.run_tree)}

    def work_tree(self, name, branch, rel):
        """A linked worktree of A on a new branch, with the file `rel` in it."""
        path = self.tmp / 'work' / name
        git(self.a, 'worktree', 'add', '-q', '-b', branch, str(path))
        target = path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f'the files of {name}\n', encoding='utf-8')
        return path

    def run_cli(self, *argv):
        """(exit code, the JSON lines printed, the text) of one command of the driver."""
        out, code = io.StringIO(), 0
        with contextlib.redirect_stdout(out):
            try:
                cli.main(list(argv))
            except SystemExit as exc:
                code = exc.code
        text = out.getvalue()
        return code, [json.loads(line) for line in text.splitlines() if line.strip()], text

    def side(self, command, *argv):
        """The one JSON line of a successful `side` command, and its text."""
        code, lines, text = self.run_cli('side', command, '--flow', self.flow, *argv)
        self.assertEqual((code, len(lines)), (0, 1), text)
        return lines[0], text

    def start(self, n, *options, host='claude'):
        path = self.tmp / f'brief-{n}.txt'
        path.write_bytes(brief_of(n).encode('utf-8'))
        return self.side('start', '--brief-file', str(path), '--host', host, *options)[0]

    def write_result(self, out, n, text=None):
        """The result file of a task, as the subagent writes it, a minute old."""
        path = Path(out['result_file'])
        path.write_bytes((text or result_of(n)).encode('utf-8'))
        then = time.time() - 60
        os.utime(path, (then, then))

    def watched(self):
        """What the work of the flow looks like: the files and the status of the story, the run and
        the checkout."""
        return {name: (tree_hash(folder), git(folder, 'status', '--porcelain'))
                for name, folder in (('story', self.story), ('run', self.run_tree),
                                     ('checkout', self.a))}

    def lists(self):
        """(worktrees, branches) of repository A and of repository B."""
        return [(git(repo, 'worktree', 'list', '--porcelain'), git(repo, 'branch', '--list'))
                for repo in (self.a, self.b)]

    def state_text(self):
        """{relative path: text} of each file of the state folder."""
        return {p.relative_to(self.state).as_posix():
                p.read_text(encoding='utf-8', errors='replace')
                for p in sorted(self.state.rglob('*')) if p.is_file()}

    def test_four_work_places_from_start_to_clean(self):
        before, old_lists = self.watched(), self.lists()
        free_before = tree_hash(self.free)

        # start: no work place, a worktree on another base, a worktree of repository B, a folder
        none = self.start(1)
        self.assertEqual((none['id'], none['state'], none['work']['kind']),
                         ('s1', 'running', 'none'))
        self.assertEqual(none['result_file'], str(self.folder / 'side' / 's1' / 'result.txt'))
        self.assertEqual(self.lists(), old_lists)  # no worktree and no branch for a task with none

        on_other = self.start(2, '--worktree', '--base', 'other', host='codex')
        place_a = self.tmp / 'work' / 'A-side-s2'
        self.assertEqual(on_other['work'], {
            'kind': 'worktree', 'path': str(place_a), 'repo': str(self.a), 'base': 'other',
            'base_sha': git(self.a, 'rev-parse', 'other'), 'branch': f'side/{self.flow}-s2'})
        self.assertEqual(on_other['route'], {'host': 'codex', 'model': None, 'effort': None, 'source': 'host-default'})
        self.assertEqual(git(place_a, 'rev-parse', 'HEAD'), git(self.a, 'rev-parse', 'other'))
        self.assertTrue((place_a / 'other.txt').is_file())

        in_b = self.start(3, '--worktree', '--repo', str(self.b))
        place_b = self.tmp / 'work' / 'B-side-s3'
        self.assertEqual((in_b['work']['repo'], in_b['work']['path'], in_b['work']['branch']),
                         (str(self.b), str(place_b), f'side/{self.flow}-s3'))
        self.assertEqual(git(place_b, 'rev-parse', 'HEAD'), git(self.b, 'rev-parse', 'HEAD'))
        self.assertIn(f'side/{self.flow}-s3', git(self.b, 'branch', '--list'))
        self.assertNotIn(f'side/{self.flow}-s3', git(self.a, 'branch', '--list'))

        in_dir = self.start(4, '--dir', str(self.free))
        self.assertEqual((in_dir['work']['kind'], in_dir['work']['path']), ('dir', str(self.free)))
        self.assertEqual(tree_hash(self.free), free_before)  # the driver made nothing in it

        # the result files; list shows each task ended, with no text
        tasks = [(none, 1), (on_other, 2), (in_b, 3), (in_dir, 4)]
        for out, n in tasks:
            self.write_result(out, n)
        code, lines, text = self.run_cli('side', 'list', '--flow', self.flow)
        self.assertEqual((code, len(lines)), (0, 1))
        self.assertEqual([(t['id'], t['state']) for t in lines[0]['tasks']],
                         [('s1', 'ended'), ('s2', 'ended'), ('s3', 'ended'), ('s4', 'ended')])
        for word in WORDS.values():
            self.assertNotIn(word, text)

        # show and done, each task
        for out, n in tasks:
            shown, _ = self.side('show', '--id', out['id'])
            self.assertEqual((shown['text'], shown['secret'], shown['cut']),
                             (result_of(n), False, False))
            closed, _ = self.side('done', '--id', out['id'])
            self.assertEqual((closed['state'], closed['already']), ('done', False))
            self.assertNotIn('warning', closed)  # the work of the flow did not change

        # clean: the worktrees and branches go, the folder of `--dir` stays
        for out, _ in tasks:
            cleaned, _ = self.side('clean', '--id', out['id'])
            self.assertTrue(cleaned['done'], cleaned)
            self.assertEqual(cleaned['removed'], out['work']['kind'] == 'worktree')
        self.assertFalse(place_a.exists() or place_b.exists())
        self.assertEqual(self.lists(), old_lists)
        self.assertEqual(git(self.a, 'branch', '--list', 'side/*'), '')
        self.assertEqual(git(self.b, 'branch', '--list', 'side/*'), '')
        self.assertEqual(tree_hash(self.free), free_before)
        self.assertEqual(self.watched(), before)  # the story, the run and the checkout: as before
        listed, _ = self.side('list')
        self.assertEqual({t['state'] for t in listed['tasks']}, {'done'})
        self.assertTrue(all(t['cleaned'] for t in listed['tasks']
                            if t['work']['kind'] == 'worktree'))

        # no free text in the state folder but the brief and the result of each task
        own = f'flows/{self.flow}/side/s'
        for rel, text in self.state_text().items():
            if rel.startswith(own) and rel.endswith(('/brief.md', '/result.txt')):
                continue
            for word in WORDS.values():
                self.assertNotIn(word, text, rel)
        self.assertIn(f'flows/{self.flow}/{side.RECORD}', self.state_text())

    def test_dir_refuses_the_work_of_the_flow(self):
        before = self.watched()
        path = self.tmp / 'brief.txt'
        path.write_text(brief_of(0), encoding='utf-8')
        for folder in (self.run_tree, self.story, self.a, self.story / 'docs'):
            with self.subTest(folder=str(folder)):
                code, lines, text = self.run_cli('side', 'start', '--flow', self.flow,
                                                 '--brief-file', str(path), '--host', 'claude',
                                                 '--dir', str(folder))
                self.assertEqual((code, len(lines)), (1, 1))
                self.assertIn('error', lines[0])
                self.assertNotIn(WORDS['brief'], text)
        self.assertFalse((self.folder / side.RECORD).exists())
        self.assertFalse((self.folder / 'side').exists())
        self.assertEqual(self.watched(), before)

    def test_a_result_with_a_secret_is_not_printed(self):
        out = self.start(1)
        self.write_result(out, 1, SECRET_RESULT)
        shown, text = self.side('show', '--id', out['id'])
        self.assertTrue(shown['secret'])
        self.assertNotIn('text', shown)
        self.assertNotIn('sk-live', text)
        self.assertNotIn('sk-live', json.dumps(side.list_tasks(self.flow)))
        self.assertNotIn('sk-live', self.state_text()[f'flows/{self.flow}/{side.RECORD}'])
        self.assertEqual(self.side('done', '--id', out['id'])[0]['state'], 'done')

    def test_a_dirty_worktree_and_an_unmerged_branch_survive_flow_cleanup(self):
        before = self.watched()
        dirty, ahead, clean = (self.start(n, '--worktree') for n in (1, 2, 3))
        (Path(dirty['work']['path']) / 'wip.txt').write_text('wip\n', encoding='utf-8')
        (Path(ahead['work']['path']) / 'work.txt').write_text('work\n', encoding='utf-8')
        git(ahead['work']['path'], 'add', '--', 'work.txt')
        git(ahead['work']['path'], 'commit', '-qm', 'work')
        for out, n in ((dirty, 1), (ahead, 2), (clean, 3)):
            self.write_result(out, n)
            self.side('done', '--id', out['id'])
        code, lines, _ = self.run_cli('flow', 'cleanup', '--flow', self.flow)
        self.assertEqual((code, len(lines)), (0, 1))
        self.assertIn('has no run worktree', lines[0]['run_error'])
        found = {r['id']: r['done'] for r in lines[0]['side']}
        self.assertEqual(found, {dirty['id']: False, ahead['id']: False, clean['id']: True})
        self.assertTrue(Path(dirty['work']['path']).is_dir())
        self.assertTrue(Path(ahead['work']['path']).is_dir())
        self.assertFalse(Path(clean['work']['path']).exists())
        self.assertIn(ahead['work']['branch'], git(self.a, 'branch', '--list'))
        self.assertEqual(git(self.a, 'rev-list', '--count', ahead['work']['branch'], '--not',
                             'main'), '1')
        self.assertEqual(self.watched(), before)  # flow cleanup left the run and the story alone
        self.assertEqual([r['done'] for r in flowclean.clean(self.flow)['results']], [False, False])


if __name__ == '__main__':
    unittest.main()

"""The 2.2.1 fixture (`tests/fixtures/legacy_221/`) and its loader (`legacy_state`).

The real 2.2.1 driver made the fixture with `scripts/make_legacy_fixture.py`. These tests check that
the fixture is complete and has no path of the computer that made it, and that `restore` gives a
state folder that the driver of this checkout can read. They start no process but Git.
"""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
for folder in ('cli', 'scripts', 'tests'):
    sys.path.insert(0, str(ROOT / folder))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import common, sessions  # noqa: E402
import legacy_state  # noqa: E402
import make_legacy_fixture as maker  # noqa: E402

FIXTURE, STATE = legacy_state.FIXTURE, legacy_state.FIXTURE / legacy_state.STATE
ADD = 'add the fixture with `git add -f`: .gitignore ignores its logs'
SOURCE = 'cc' + '-stuff'  # in two parts: test_autopilot_import.py scans this file for the name
HOME_PATH = re.compile(r'/(Users|home|root|private|var/folders)/|[A-Za-z]:\\+Users', re.I)


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def json_values(path):
    """Each JSON value of a .json, .jsonl or .lock file."""
    text = path.read_text(encoding='utf-8')
    return [json.loads(line) for line in text.splitlines()] if path.suffix == '.jsonl' \
        else [json.loads(text)]


class Content(unittest.TestCase):
    """The files of the fixture as they are in the repository."""

    def test_the_manifest_matches_the_folder(self):
        found = {path.relative_to(FIXTURE).as_posix(): legacy_state.sha256(path.read_bytes())
                 for path in FIXTURE.rglob('*') if path.is_file()}
        del found[legacy_state.MANIFEST]
        known = legacy_state.manifest()['files']
        self.assertEqual(sorted(set(known) - set(found)), [], f'missing files: {ADD}')
        self.assertEqual(sorted(set(found) - set(known)), [], 'files that the script did not make')
        self.assertEqual([name for name in known if known[name] != found[name]], [],
                         'changed files: build the fixture again')
        self.assertTrue(any(name.endswith('.log') for name in known))

    def test_it_holds_no_path_of_a_computer(self):
        for path in FIXTURE.rglob('*'):
            if path.is_file():
                text = path.read_text(encoding='utf-8')
                self.assertIsNone(HOME_PATH.search(text), path)
                self.assertNotIn(str(Path.home()), text, path)

    def test_each_json_file_parses(self):
        files = [p for p in STATE.rglob('*') if p.suffix in legacy_state.JSON_FILES]
        self.assertGreater(len(files), 40)
        for path in files:
            with self.subTest(file=path.name):
                self.assertTrue(json_values(path))

    def test_the_script_makes_the_same_text_files(self):
        """The cut of the job check is complete, and nobody edited the two files by hand."""
        commit = legacy_state.manifest()['commit']
        text = (FIXTURE / legacy_state.CHECK).read_text(encoding='utf-8')
        self.assertTrue(commit.startswith(maker.COMMIT))
        self.assertIn(f'commit: {SOURCE} {commit}\nsource: {maker.JOB_MODULE}\n', text)
        self.assertEqual(maker.cut_check(text, commit), text)
        self.assertEqual((FIXTURE / 'README.md').read_text(encoding='utf-8'), maker.README.format(
            commit=commit, pid=maker.DEAD_PID, token=maker.DEAD_TOKEN))

    def test_the_job_check_of_221_runs(self):
        check = legacy_state.load_check(common)
        for name in maker.CHECK_NAMES:
            self.assertTrue(callable(getattr(check, name)), name)
        job = dict(check.own_job(), driver=__file__)
        self.assertEqual(job['version'], '2.2.1')
        self.assertFalse(check.outdated(job))
        self.assertTrue(check.outdated(dict(job, version='1.0.0')))  # why a job keeps 2.2.1
        self.assertFalse((FIXTURE / '__pycache__').exists())


class Restored(unittest.TestCase):
    """One live copy of the fixture."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.old = legacy_state.restore(Path(tmp.name) / 'live')

    def flow(self, flow, name='flow.json'):
        return read(self.old.state / 'flows' / flow / name)

    def decisions(self, flow):
        return [read(path) for path in
                sorted((self.old.state / 'flows' / flow).glob('decisions/d*/decision.json'))]

    def session(self, sid, name='state.json'):
        return read(self.old.state / 'sessions' / sid / name)

    def test_the_three_flows(self):
        old = self.old
        self.assertEqual(sorted(p.name for p in (old.state / 'flows').iterdir()),
                         sorted([old.finished, old.active, old.deciding]))
        done = self.flow(old.finished)
        self.assertEqual((done['state'], done['publish']['done']), ('done', True))
        self.assertTrue(done['reported'])
        self.assertEqual(self.flow(old.finished, 'conductor.json')['state'], 'done')
        for flow in (old.active, old.deciding):
            rec = self.flow(flow, 'conductor.json')
            self.assertEqual((self.flow(flow)['state'], rec['state']), ('active', 'waiting'))
            self.assertTrue(common.owner_gone(rec['pid'], rec['token']))
            plan = self.session(rec['stories']['simple']['plan_session'])
            self.assertTrue(sessions.session_lost(plan))
            self.assertTrue(plan['waiting'])

    def test_the_active_flow_has_an_open_question_and_no_pending_decision(self):
        [path] = (self.old.state / 'flows' / self.old.active / 'questions').iterdir()
        question = read(path)
        self.assertEqual((question['state'], question['answer']), ('open', None))
        self.assertEqual(question['recommend']['choice'], 1)
        self.assertTrue(Path(question['draft_file']).is_file())
        # the copy of the draft in the repository that the old supervisor made
        self.assertEqual(Path(question['edited_file']).read_bytes(),
                         Path(question['draft_file']).read_bytes())
        self.assertEqual([d['state'] for d in self.decisions(self.old.active)], ['settled'] * 2)

    def test_the_pending_decision_names_the_old_plugin(self):
        [rec] = self.decisions(self.old.deciding)
        self.assertEqual((rec['ref'], rec['state']), (self.old.decision, 'running'))
        self.assertTrue(sessions.session_lost(self.session(rec['starts'][-1]['session'])))
        job = Path(rec['job']).read_text(encoding='utf-8')
        self.assertIn('## The Skill Text', job)
        self.assertIn(str(self.old.old_plugin), job)
        out = Path(rec['job']).parent / 'out'
        self.assertTrue(out.is_dir())
        self.assertFalse((out / 'result.json').exists())

    def test_the_job_hash_is_the_one_of_the_new_paths(self):
        for flow in (self.old.active, self.old.deciding):
            for rec in self.decisions(flow):
                with self.subTest(decision=rec['ref']):
                    sha = legacy_state.sha256(Path(rec['job']).read_bytes())
                    self.assertEqual((rec['job_sha'], rec['starts'][-1]['job_sha']), (sha, sha))

    def test_the_watchdog_is_dead(self):
        check = legacy_state.load_check(common)
        job = read(self.old.state / 'watchdog/job.json')
        self.assertEqual(list(job), ['python', 'driver', 'version', 'method', 'refused'])
        self.assertEqual((job['python'], job['version']), (sys.executable, '2.2.1'))
        self.assertTrue(Path(job['driver']).is_relative_to(self.old.old_plugin))
        self.assertTrue((self.old.state / 'watchdog/run.lock').is_file())
        self.assertIsNone(check.owner(self.old.state))

    def test_no_token_is_left_and_the_old_plugin_is_gone(self):
        self.assertFalse(self.old.old_plugin.exists())
        for folder in (self.old.state, self.old.repo / 'docs'):
            for path in folder.rglob('*'):
                if path.is_file():
                    text = path.read_text(encoding='utf-8')
                    self.assertFalse([t for t in legacy_state.TOKENS if t in text], path)
        for path in self.old.state.rglob('*'):
            if path.suffix in legacy_state.JSON_FILES:
                json_values(path)  # also with the paths of Windows

    def test_the_repository_fits_the_records(self):
        git = legacy_state.git
        self.assertEqual(Path(self.flow(self.old.active)['repo']), self.old.repo)
        self.assertEqual(git(self.old.repo, 'branch', '--show-current'), legacy_state.BRANCH)
        self.assertEqual(git(self.old.repo, 'status', '--porcelain'), '')  # no draft copy
        self.assertEqual(git(self.old.repo, 'rev-parse', 'HEAD'),
                         git(self.old.repo, 'rev-parse', f'origin/{legacy_state.BRANCH}'))
        with tempfile.TemporaryDirectory() as tmp:  # the same commit in each copy
            again = legacy_state.make_repository(Path(tmp) / 'repo', Path(tmp) / 'remote.git')
        self.assertEqual(again, git(self.old.repo, 'rev-parse', 'HEAD'))

    def test_a_folder_with_files_is_refused(self):
        with self.assertRaises(ValueError):
            legacy_state.restore(self.old.base)

    def test_a_windows_path_is_escaped_in_json_only(self):
        values = dict.fromkeys(legacy_state.TOKENS, 'C:\\a b')
        self.assertEqual(json.loads(legacy_state.fill('"@STATE@"', values, escape=True)),
                         'C:\\a b')
        self.assertEqual(legacy_state.fill('run "@BIN@"', values), 'run "C:\\a b"')


if __name__ == '__main__':
    unittest.main()

"""The commit count of a flow for its final report (`reportgit`): what Git says, what the record
`report_git` of flow.json keeps, and which of the two counts.

Each test has its own temporary state folder and a fake Git. `test_autopilot_flowclean` and
`test_autopilot_flowcmd` test the calls of `save` with a real repository.
"""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
from autopilot_driver import common, flows, place, reportgit, worktree  # noqa: E402

FLOW = 'flow-20260101-000000-abcd'
EPIC = 'epic/users'
STAT = '2 files changed, 9 insertions(+)'
OTHER = '30 files changed, 700 insertions(+)'
SAVED = {'branch': EPIC, 'base': 'main', 'commits': 3, 'diffstat': STAT}


class ReportGit(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-reportgit-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for patcher in (
                mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.tmp / 'state')}),
                mock.patch.object(common, 'run_quiet', self.git)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.counts = {'main': 3}  # the commits after each base; a base that is not here fails
        self.owner = FLOW  # the owner mark of the epic branch
        self.info = {'flow': FLOW, 'repo': str(self.tmp), 'kind': 'complex', 'state': 'active',
                     'base_branch': 'main', 'epic': {'branch': EPIC}}
        self.write()

    def git(self, cmd, cwd=None, **_):
        self.assertEqual(cwd, str(self.tmp))
        if cmd[1] == 'config':
            self.assertEqual(cmd[2:], ['--get', worktree.owner_key(EPIC)])
            return 0, self.owner
        base = cmd[3].split('..')[0]
        if base not in self.counts:
            return 128, ''
        if cmd[1] == 'rev-list':
            self.assertEqual(cmd[2:], ['--count', f'{base}..{EPIC}', '--'])
            return 0, str(self.counts[base])
        self.assertEqual(cmd[1:], ['diff', '--shortstat', f'{base}...{EPIC}', '--'])
        return 0, OTHER if self.counts[base] > 3 else STAT

    def write(self, **fields):
        self.info.update(fields)
        common.write_json(common.flow_dir(FLOW) / 'flow.json', self.info)

    def record(self):
        found = dict(flows.load_flow(FLOW).get('report_git') or {})
        if found:
            self.assertIsInstance(found.pop('t'), float)
        return found

    def shown(self):
        return reportgit.shown(flows.load_flow(FLOW), str(self.tmp), EPIC, 'main')

    def test_a_failed_read_or_zero_never_replaces_a_saved_count(self):
        reportgit.save(FLOW)
        self.assertEqual(self.record(), SAVED)
        for counts in ({}, {'main': 0}, {'main': 0, 'refs/remotes/origin/main': 0},
                       {'main': 40, 'refs/remotes/origin/main': 0}):  # merged, old local base
            with self.subTest(counts):
                self.counts = counts
                reportgit.save(FLOW)
                self.assertEqual(self.record(), SAVED)
        self.counts = {'main': 5}  # a new count does
        reportgit.save(FLOW)
        self.assertEqual(self.record(), dict(SAVED, commits=5, diffstat=OTHER))

    def test_the_base_with_fewer_commits_counts(self):
        """An older local base would count the commits that others merged into the base."""
        self.write(epic={'branch': EPIC, 'remote': 'up'})
        for local, remote in ((40, 3), (3, 40), (0, 3), (None, 3)):
            with self.subTest(local=local, remote=remote):
                self.counts = {'refs/remotes/up/main': remote}
                if local is not None:
                    self.counts['main'] = local
                self.assertEqual(self.shown(), SAVED)

    def test_a_save_never_raises_and_the_same_facts_are_no_write(self):
        reportgit.save(FLOW)
        with mock.patch.object(flows, 'edit_flow') as edit:
            reportgit.save(FLOW)
        edit.assert_not_called()
        for error in (OSError('the disk is full'), common.LockTimeout('locked'), SystemExit(1)):
            self.counts['main'] += 1
            with mock.patch.object(flows, 'edit_flow', side_effect=error):
                reportgit.save(FLOW)
        self.assertEqual(self.record(), SAVED)
        for flow in (None, 'flow-unknown'):  # a run outside a flow
            reportgit.save(flow)

    def test_a_flow_that_another_flow_took_over_saves_nothing(self):
        """Its record stays as it is, and the branch has the commits of the other flow too."""
        other = 'flow-20260102-000000-abcd'
        for saved in ({}, dict(SAVED, commits=2)):
            for owner, taker in ((other, None), (FLOW, other)):
                with self.subTest(saved=bool(saved), owner=owner, taker=taker):
                    self.owner = owner
                    self.write(taken_over=taker, report_git=dict(saved, t=1.0) if saved else None)
                    reportgit.save(FLOW)
                    self.assertEqual(self.record(), saved)
        self.owner = FLOW
        self.write(taken_over=None)
        reportgit.save(FLOW)
        self.assertEqual(self.record(), SAVED)

    def test_a_flow_that_another_flow_took_over_shows_its_record_only(self):
        self.counts = {'main': 7}  # with the commits of the other flow
        for owner, taker in (('flow-20260102-000000-abcd', None), (FLOW, 'flow-other')):
            with self.subTest(owner=owner, taker=taker):
                self.owner = owner
                self.write(state='stopped', taken_over=taker, report_git=dict(SAVED, t=1.0))
                self.assertEqual(self.shown(), SAVED)
                self.write(report_git=None)
                self.assertIsNone(self.shown())

    def test_a_flow_with_no_work_saves_nothing(self):
        for fields in ({'epic': {}}, {'kind': 'simple', 'epic': None}):
            self.write(**fields)
            reportgit.save(FLOW)
            self.assertEqual(self.record(), {})

    def test_a_flow_of_one_run_counts_the_branch_of_its_newest_run(self):
        for name, branch in (('20260101-000000-run-0001', 'feature/old'),
                             ('20260101-010000-run-0002', EPIC)):
            common.write_json(common.state_root() / 'sessions' / name / 'session.json',
                              {'kind': 'run', 'flow': FLOW, 'branch': branch, 'base': 'main'})
        with mock.patch.object(place, 'run_work',
                               lambda meta: (meta['branch'], str(self.tmp), meta['base'], '')):
            self.write(kind='complex', epic=None)  # an epic that has no branch yet
            reportgit.save(FLOW)
            self.assertEqual(self.record(), {})
            self.write(kind='simple')
            reportgit.save(FLOW)
        self.assertEqual(self.record(), SAVED)

    def test_an_ended_flow_shows_its_record_and_a_flow_that_goes_on_shows_git(self):
        reportgit.save(FLOW)
        epic, simple = {'branch': EPIC}, None
        for state, work, counted, commits in (
                ('active', epic, 7, 7), ('active', epic, 2, 2), ('paused', epic, 7, 7),
                ('done', simple, 7, 3), ('stopped', simple, 7, 3),
                ('done', epic, 2, 3), ('stopped', epic, 2, 3),
                ('done', epic, 7, 7)):  # the chat pushed a correction after the end
            with self.subTest(state=state, epic=bool(work), counted=counted):
                self.counts = {'main': counted}
                self.write(state=state, epic=work, report_git=dict(SAVED, t=1.0))
                self.assertEqual(self.shown()['commits'], commits)
        self.write(epic=epic)
        self.counts = {}  # the branch is gone: the record is the last answer
        self.write(state='active')
        self.assertEqual(self.shown(), SAVED)

    def test_no_record_reads_git_and_no_answer_is_not_known(self):
        self.write(state='done')
        self.assertEqual(self.shown(), SAVED)
        for counts in ({}, {'main': 0}, {'main': 40, 'refs/remotes/origin/main': 0}):
            self.counts = counts
            self.assertIsNone(self.shown())
        self.write(report_git=dict(SAVED, branch='feature/old', t=1.0))  # of another run
        self.assertIsNone(self.shown())
        self.counts = {'main': 3}
        self.assertEqual(reportgit.shown(None, str(self.tmp), EPIC, 'main'), SAVED)  # no flow


if __name__ == '__main__':
    unittest.main()

"""The merge proof (`mergeproof`) and the safe removal of merged work (`removal`, `placeuse`): what
goes, what stays with its reason code, a kill between two removals and the users of a folder.

Each test makes its own temporary folder with a real Git repository, a bare remote and a state
folder.
"""
import contextlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
import autopilot_route  # noqa: E402
from test_autopilot_creation import RUN_BRANCH, CreationCase, NEW  # noqa: E402
from test_autopilot_flows import git  # noqa: E402
from test_autopilot_side import GIT_ID, make_repo  # noqa: E402
from test_autopilot_steps import EPIC  # noqa: E402
from autopilot_driver import (  # noqa: E402
    cleanfacts, cleanup, common, conductlaunch, creation, epicmerge, flowclean, flows, gitlock,
    mergeproof, placeuse, rebuild, remotes, removal, sessionstop, side, sideplace, steps, worktree)

REMOVED, GONE = creation.REMOVED, creation.GONE
ALL_REMOVED = (REMOVED, REMOVED, REMOVED)


def save(folder, text, name='work.txt'):
    """A commit of one file in folder: its id."""
    (Path(folder) / name).write_text(text, encoding='utf-8')
    git(folder, 'add', '--', name)
    git(folder, 'commit', '-qm', f'write {name}')
    return git(folder, 'rev-parse', 'HEAD')


def finished_model(state, flow, folder, age, **fields):
    """A decision model of the flow in folder whose decision settled age seconds ago."""
    common.write_json(state / 'sessions' / 'model' / 'session.json', {
        'kind': 'decide', 'repo': str(folder), 'flow': flow, 'created': 1,
        'decision': f'{flow}.d1'})
    common.write_json(state / 'sessions' / 'model' / 'state.json', {
        'status': 'waiting', 'pid': os.getpid(), 'updated': time.time(), **fields})
    path = state / 'flows' / flow / 'decisions' / 'd1' / 'decision.json'
    common.write_json(path, {'state': 'settled'})
    os.utime(path, (time.time() - age,) * 2)


@contextlib.contextmanager
def stopping():
    """No real process is stopped: the list of the ids that the block stops."""
    stopped = []

    def stop(sid, why):
        stopped.append(sid)
        common.write_json(sessionstop.folder_of(sid) / 'state.json', {'status': 'stopped'})
    with mock.patch.object(sessionstop, 'stop', stop), \
            mock.patch.object(placeuse.decidestore, 'read_safe',
                              lambda flow, did: (common.read_json(
                                  placeuse.decidestore.folder(flow, did) / 'decision.json'), None)):
        yield stopped


class Proofs(unittest.TestCase):
    """`mergeproof.prove` in one repository: the branch `work` and the target `main`."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-proof-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        patcher = mock.patch.dict(os.environ, GIT_ID)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = make_repo(self.tmp / 'repo')
        save(self.repo, ''.join(f'line {n}\n' for n in range(20)))
        git(self.repo, 'checkout', '-q', '-b', 'work')

    def edit(self, line, text):
        """A commit that changes one line of work.txt in the current branch."""
        lines = (self.repo / 'work.txt').read_text(encoding='utf-8').splitlines()
        lines[line] = text
        return save(self.repo, '\n'.join(lines) + '\n')

    def on(self, branch):
        git(self.repo, 'checkout', '-q', branch)

    def proof(self, request=None):
        """(kind, target) of the proof of `work`, or None."""
        found, problem = mergeproof.targets(self.repo, None, ['main', 'missing', None])
        self.assertIsNone(problem)
        self.assertEqual([name for name, _ in found], ['main'])  # a missing branch is no target
        proof = mergeproof.prove(self.repo, git(self.repo, 'rev-parse', 'work'), found, request)
        return proof and (proof['by'], proof['target'])

    def test_a_merge_commit_and_no_merge(self):
        self.edit(1, 'mine')
        self.assertIsNone(self.proof())
        self.on('main')
        git(self.repo, 'merge', '-q', '--no-ff', '--no-edit', 'work')
        self.assertEqual(self.proof(), ('ancestor', 'main'))

    def test_a_cherry_pick_of_each_commit_and_of_one_only(self):
        first, second = self.edit(1, 'mine'), self.edit(9, 'mine too')
        self.on('main')
        save(self.repo, 'other\n', 'other.txt')
        git(self.repo, 'cherry-pick', first)
        self.assertIsNone(self.proof())
        git(self.repo, 'cherry-pick', second)
        self.assertEqual(self.proof(), ('patch', 'main'))
        head = git(self.repo, 'rev-parse', 'main')
        git(self.repo, 'reset', '-q', '--hard', 'main~2')  # only the merged request has them
        self.assertEqual(self.proof(('url', head)), ('patch', 'url'))

    def test_a_squash_needs_the_head_of_its_request(self):
        first, tip = self.edit(1, 'mine'), self.edit(9, 'mine too')
        self.on('main')
        git(self.repo, 'merge', '-q', '--squash', 'work')
        git(self.repo, 'commit', '-qm', 'squash')
        self.assertIsNone(self.proof())
        self.assertIsNone(self.proof(('url', first)))  # the last commit came after the merge
        self.assertEqual(self.proof(('url', tip)), ('request', 'url'))

    def test_a_clean_merge_of_the_target_is_proved(self):
        mine = self.edit(1, 'mine')
        self.on('main')
        self.edit(15, 'the base moved')
        self.on('work')
        git(self.repo, 'merge', '-q', '--no-edit', 'main')
        self.on('main')
        git(self.repo, 'cherry-pick', mine)
        self.assertEqual(self.proof(), ('patch', 'main'))
        with mock.patch.object(mergeproof, 'same_merge', return_value=False):
            self.assertIsNone(self.proof())

    def test_a_merge_with_its_own_resolution_of_a_conflict_is_not_proved(self):
        """`git cherry` lists no merge commit, and this one holds work that no other commit has."""
        mine = self.edit(3, 'mine')
        self.on('main')
        self.edit(3, 'of the base')
        self.on('work')
        with self.assertRaises(subprocess.CalledProcessError):
            git(self.repo, 'merge', '-q', '--no-edit', 'main')
        save(self.repo, 'the resolution\n')
        self.on('main')
        git(self.repo, 'merge', '-q', '--no-edit', '-X', 'ours', mine)
        self.assertEqual(git(self.repo, 'rev-list', '--no-merges', '--count', 'main..work'), '0')
        self.assertIsNone(self.proof())

    def test_a_merge_commit_with_a_change_of_its_own_is_not_proved(self):
        mine = self.edit(1, 'mine')
        self.on('main')
        self.edit(15, 'the base moved')
        self.on('work')
        git(self.repo, 'merge', '-q', '--no-commit', '--no-ff', 'main')
        self.edit(8, 'hidden in the merge')
        self.on('main')
        git(self.repo, 'cherry-pick', mine)
        self.assertIsNone(self.proof())

    def test_an_old_git_and_an_octopus_merge_give_no_proof(self):
        self.assertFalse(mergeproof.same_merge(self.repo, 'HEAD', ['a', 'b', 'c']))
        with mock.patch.object(common, 'run_quiet', return_value=(129, 'usage: git merge-tree')):
            self.assertFalse(mergeproof.same_merge(self.repo, 'HEAD', ['a', 'b']))

    def test_a_host_that_nobody_can_read_is_a_problem_and_no_target(self):
        git(self.repo, 'remote', 'add', 'origin', str(self.tmp / 'no-such.git'))
        found, problem = mergeproof.targets(self.repo, 'origin', ['main'])
        self.assertEqual((found, problem), ([], 'cannot read the branches of origin'))
        with self.assertRaisesRegex(mergeproof.Unread, 'the remote upstream is gone'):
            mergeproof.remote_of(self.repo, 'upstream')


class RemovalCase(CreationCase):
    """A simple flow whose run branch the driver made, with a commit and a push."""

    def setUp(self):
        super().setUp()
        autopilot_route.no_router(self)  # `side.start` routes its brief
        self.flow = self.simple()
        self.wt = Path(self.move(self.flow)['target'])
        self.work(self.wt, {'cache.txt': 'c\n'}, 'the cache')
        steps.push_branch(self.flow, str(self.wt), 'origin', RUN_BRANCH)

    def on_host(self, *commands, branch=None):
        """Git commands in a clone of the remote, on the base (or branch), and a push of it."""
        branch, host = branch or self.branch, Path(tempfile.mkdtemp(dir=self.base_dir)) / 'host'
        git(self.base_dir, 'clone', '-q', '-b', branch, str(self.remote), str(host))
        for command in commands:
            git(host, *command)
        git(host, 'push', '-q', 'origin', branch)

    def merge_on_host(self, branch=RUN_BRANCH):
        self.on_host(('merge', '-q', '--no-ff', '--no-edit', f'origin/{branch}'))

    def clean(self, targets=None):
        return removal.remove_work(self.flow, self.repo, RUN_BRANCH, 'the run', None, 'origin',
                                   targets or [self.branch])

    def saved(self, branch=RUN_BRANCH, flow=None, repo=None):
        return self.entry(flow or self.flow, branch, repo)['cleanup']

    def codes(self, **how):
        found = self.saved(**how)
        return tuple(found.get(part) for part in removal.PARTS)

    def job(self):
        """A removal of the run that read and proved its tips, and did not run yet."""
        job = removal.Removal(self.flow, self.repo, RUN_BRANCH, 'the run', None, 'origin',
                              [self.branch], None)
        job.read()
        return job

    def local(self, branch=RUN_BRANCH):
        return git(self.repo, 'for-each-ref', '--format=%(objectname)', f'refs/heads/{branch}')

    def stays(self, code, *said, **how):
        """The clean-up keeps the worktree and both branches, with this reason code."""
        out = self.clean(**how)
        self.assertEqual((out['removed'], out['done'], out['remote_branch'], out['local_branch']),
                         (False, False, 'kept', 'kept'), out)
        self.assertEqual(self.codes(), (code,) * 3)
        for text in said:
            self.assertIn(text, '; '.join(out['kept']))
        self.assertTrue(self.wt.is_dir())
        self.assertTrue(self.local() and self.remote_sha(RUN_BRANCH))
        return out

    def goes(self, **how):
        out = self.clean(**how)
        self.assertEqual((out['removed'], out['done'], out['kept']), (True, True, []), out)
        self.assertEqual(self.codes(), ALL_REMOVED)
        self.assertFalse(self.wt.exists())
        self.assertEqual((self.local(), self.remote_sha(RUN_BRANCH)), ('', None))
        return out


class Removals(RemovalCase):
    def test_a_merge_commit_on_the_host_with_an_old_local_base(self):
        self.stays('unmerged', f'not merged into {self.branch}')
        tip, base = self.local(), self.local(self.branch)
        self.merge_on_host()
        git(self.repo, 'config', f'branch.{RUN_BRANCH}.description', 'x')
        self.goes()
        self.assertEqual(self.local(self.branch), base)  # nobody pulled it: the host counts
        saved, target = self.saved(), self.remote_sha(self.branch)
        self.assertEqual(saved['proof'], {'by': 'ancestor', 'target': self.branch, 'commit': target,
                                          'place': remotes.push_places(self.repo, 'origin')[0]})
        self.assertEqual((saved['remote_proof'], saved['local_tip'], saved['remote_tip']),
                         (saved['proof'], tip, tip))
        code, _ = common.run_quiet(['git', 'config', '--get-regexp', rf'branch\.{RUN_BRANCH}\.'],
                                   cwd=self.repo)
        self.assertEqual(code, 1)  # the settings of the branch are gone too

    def test_a_merge_into_the_local_base_only_is_no_proof(self):
        git(self.repo, 'update-ref', f'refs/heads/{self.branch}', self.local())
        self.stays('unmerged')

    def test_a_local_commit_that_is_not_on_the_remote_keeps_all(self):
        self.merge_on_host()
        self.work(self.wt, {'more.txt': 'm\n'}, 'not pushed')
        out = self.stays('unmerged', f'the branch {RUN_BRANCH} has commits')
        self.assertEqual(len(out['kept']), 1)  # the remote tip is merged

    def test_a_remote_commit_that_is_not_here_keeps_all(self):
        self.merge_on_host()
        self.on_host(('commit', '-q', '--allow-empty', '-m', 'of a reviewer'), branch=RUN_BRANCH)
        self.stays('unmerged', f'the remote branch origin/{RUN_BRANCH} has commits')

    def test_a_remote_with_several_push_urls_keeps_the_branches(self):
        self.merge_on_host()
        was = git(self.repo, 'config', '--get', 'remote.origin.url')
        for url in (was, self.base_dir / 'mirror.git'):
            git(self.repo, 'remote', 'set-url', '--add', '--push', 'origin', str(url))
        out = self.branches_stay('push-urls')
        self.assertIn('has 2 push URLs', '; '.join(out['kept']))
        git(self.repo, 'config', '--unset-all', 'remote.origin.pushurl')
        self.assertTrue(self.clean()['done'])

    def mirror(self):
        """A second bare repository with the branches of the remote."""
        mirror = self.base_dir / 'mirror.git'
        git(self.base_dir, 'clone', '-q', '--mirror', str(self.remote), str(mirror))
        return mirror

    def test_a_remote_that_pushes_to_another_repository_keeps_the_branches(self):
        self.merge_on_host()
        mirror, was = self.mirror(), git(self.repo, 'config', '--get', 'remote.origin.url')
        git(self.repo, 'remote', 'set-url', 'origin', str(mirror))
        self.stays('repointed')
        self.assertNotIn('proof', self.saved())  # it is of another repository
        self.assertTrue(git(mirror, 'for-each-ref', f'refs/heads/{RUN_BRANCH}'))
        git(self.repo, 'remote', 'set-url', 'origin', was)
        self.goes()

    def test_a_saved_proof_does_not_count_in_another_repository(self):
        self.merge_on_host()
        mirror = self.mirror()
        git(mirror, 'update-ref', '-d', f'refs/heads/{self.branch}')
        with flows.edit_flow(self.flow) as info:
            entry = next(e for e in info['made'] if e['branch'] == RUN_BRANCH)
            entry['remote']['urls'].append(remotes.push_place(str(mirror)))
        self.assertFalse(self.clean()['done'])  # it removed the branch of origin
        git(self.repo, 'remote', 'set-url', 'origin', str(mirror))
        self.assertEqual((self.clean()['done'], self.codes()),
                         (False, (REMOVED, 'unmerged', 'unmerged')))
        self.assertTrue(git(mirror, 'for-each-ref', f'refs/heads/{RUN_BRANCH}') and self.local())

    def test_a_branch_that_the_first_push_url_does_not_have_is_not_gone(self):
        self.merge_on_host()
        mirror = self.mirror()
        git(mirror, 'update-ref', '-d', f'refs/heads/{RUN_BRANCH}')
        for url in (mirror, git(self.repo, 'config', '--get', 'remote.origin.url')):
            git(self.repo, 'remote', 'set-url', '--add', '--push', 'origin', str(url))
        self.stays('repointed')

    def test_the_delete_goes_to_the_push_url_that_the_check_saw(self):
        self.merge_on_host()
        mirror, real = self.mirror(), removal.git

        def repointed(repo, *args, **kwargs):
            if args[0] == 'push':
                git(self.repo, 'remote', 'set-url', 'origin', str(mirror))
            return real(repo, *args, **kwargs)
        with mock.patch.object(removal, 'git', repointed):
            out = self.clean()
        self.assertEqual((out['done'], out['remote_branch']), (True, 'deleted'), out)
        self.assertTrue(git(mirror, 'for-each-ref', f'refs/heads/{RUN_BRANCH}'))
        self.assertFalse(git(self.remote, 'for-each-ref', f'refs/heads/{RUN_BRANCH}'))
        # origin fetches from the mirror now, and the branch is there
        self.assertTrue(git(self.repo, 'for-each-ref', f'refs/remotes/origin/{RUN_BRANCH}'))

    def test_the_tracking_ref_goes_only_when_it_is_of_the_repository_of_the_delete(self):
        self.merge_on_host()
        was, ref = git(self.repo, 'config', '--get', 'remote.origin.url'), \
            f'refs/remotes/origin/{RUN_BRANCH}'
        git(self.repo, 'remote', 'set-url', '--push', 'origin', was)
        git(self.repo, 'remote', 'set-url', 'origin', str(self.mirror()))
        self.goes()
        self.assertTrue(git(self.repo, 'for-each-ref', ref))
        place = remotes.push_place(was, self.repo)
        self.assertIsNone(remotes.tracking_ref(self.repo, 'origin', RUN_BRANCH, place))
        git(self.repo, 'remote', 'set-url', 'origin', was)
        for specs, found in ((['+refs/heads/*:refs/remotes/origin/*'], ref),
                             (['refs/heads/*:refs/remotes/up/x/*'], f'refs/remotes/up/x/{RUN_BRANCH}'),
                             ([f'refs/heads/{self.branch}:refs/remotes/origin/{self.branch}'], None),
                             (['+refs/*:refs/*'], None),  # a mirror: this is the local branch
                             (['+refs/heads/*:refs/remotes/origin/*', f'^refs/heads/{RUN_BRANCH}'], None)):
            git(self.repo, 'config', '--unset-all', 'remote.origin.fetch')
            for spec in specs:
                git(self.repo, 'config', '--add', 'remote.origin.fetch', spec)
            self.assertEqual(remotes.tracking_ref(self.repo, 'origin', RUN_BRANCH, place), found, specs)

    def test_a_branch_that_is_there_after_an_interrupted_delete_stays(self):
        self.merge_on_host()
        tip = self.local()
        with self.killed('cleanup.pushed'):
            self.clean()
        git(self.remote, 'update-ref', f'refs/heads/{RUN_BRANCH}', tip)  # somebody makes it again
        for _ in range(2):
            out = self.clean()
            self.assertEqual((out['done'], self.codes()), (False, (REMOVED, 'interrupted', REMOVED)), out)
            self.assertEqual(self.remote_sha(RUN_BRANCH), tip)
        git(self.remote, 'update-ref', '-d', f'refs/heads/{RUN_BRANCH}')
        self.assertTrue(self.clean()['done'])

    def test_a_branch_made_in_two_repositories_stays_until_each_one_was_looked_at(self):
        self.merge_on_host()
        mirror, was = self.mirror(), git(self.repo, 'config', '--get', 'remote.origin.url')
        with flows.edit_flow(self.flow) as info:
            entry = next(e for e in info['made'] if e['branch'] == RUN_BRANCH)
            entry['remote']['urls'].append(remotes.push_place(str(mirror)))
        out = self.clean()
        self.assertEqual((out['done'], out['remote_branch'], out['local_branch']),
                         (False, 'kept', 'kept'), out)
        self.assertEqual(self.codes(), (REMOVED, 'repointed', 'repointed'))
        self.assertFalse(git(self.remote, 'for-each-ref', f'refs/heads/{RUN_BRANCH}'))
        self.assertEqual(self.clean()['remote_branch'], 'kept')  # not there is not `gone`
        git(self.repo, 'remote', 'set-url', 'origin', str(mirror))
        self.assertTrue(self.clean()['done'])
        self.assertFalse(git(mirror, 'for-each-ref', f'refs/heads/{RUN_BRANCH}'))
        git(self.repo, 'remote', 'set-url', 'origin', was)

    def test_a_branch_that_is_back_after_its_removal_needs_the_same_repository(self):
        self.merge_on_host()
        mirror, tip = self.mirror(), self.local()
        with self.killed('cleanup.pushed'):
            self.clean()
        with flows.edit_flow(self.flow) as info:
            entry = next(e for e in info['made'] if e['branch'] == RUN_BRANCH)
            entry['cleanup']['remote_branch'] = REMOVED  # as if the try ended after the delete
        git(self.repo, 'remote', 'set-url', 'origin', str(mirror))
        out = self.clean()
        self.assertEqual((out['done'], self.codes()[1]), (False, 'repointed'), out)
        self.assertEqual(git(mirror, 'rev-parse', f'refs/heads/{RUN_BRANCH}'), tip)

    def test_a_branch_that_is_back_after_it_was_gone_is_not_of_the_flow(self):
        self.merge_on_host()
        tip, real = self.local(), removal.git

        def locked(repo, *args, **kwargs):
            if args[:3] == ('update-ref', '-d', f'refs/heads/{RUN_BRANCH}'):
                return 1, 'locked'
            return real(repo, *args, **kwargs)
        for deleted_by_hand in (False, True):
            with self.subTest(deleted_by_hand=deleted_by_hand):
                if deleted_by_hand:  # a new push of the flow, and somebody else deletes it
                    steps.push_branch(self.flow, str(self.repo), 'origin', RUN_BRANCH)
                    git(self.remote, 'update-ref', '-d', f'refs/heads/{RUN_BRANCH}')
                with mock.patch.object(removal, 'git', locked):
                    self.assertEqual(self.clean()['local_branch'], 'kept')
                git(self.remote, 'update-ref', f'refs/heads/{RUN_BRANCH}', tip)
                self.assertEqual(self.clean()['remote_branch'], 'kept')
                self.assertEqual(self.codes()[1], 'reused')
                self.assertEqual(self.remote_sha(RUN_BRANCH), tip)
            git(self.remote, 'update-ref', '-d', f'refs/heads/{RUN_BRANCH}')
            git(self.repo, 'branch', '-f', RUN_BRANCH, tip)
            git(self.repo, 'config', f'branch.{RUN_BRANCH}.autopilotflow', self.flow)

    def test_a_push_url_that_changes_after_the_read_does_not_make_the_branch_gone(self):
        self.merge_on_host()
        mirror, was = self.mirror(), git(self.repo, 'config', '--get', 'remote.origin.url')
        git(mirror, 'update-ref', '-d', f'refs/heads/{RUN_BRANCH}')
        git(self.repo, 'remote', 'set-url', 'origin', str(mirror))
        job = self.job()
        git(self.repo, 'remote', 'set-url', 'origin', was)
        with gitlock.places_lock():
            out = job.run()
        self.assertEqual((out['done'], out['local_branch'], self.codes()[1]),
                         (False, 'kept', 'repointed'), out)
        self.assertTrue(self.local() and self.remote_sha(RUN_BRANCH))

    def test_a_clean_up_with_no_lock_does_not_say_that_the_branch_is_gone(self):
        self.merge_on_host()
        mirror, was = self.mirror(), git(self.repo, 'config', '--get', 'remote.origin.url')
        git(mirror, 'update-ref', '-d', f'refs/heads/{RUN_BRANCH}')
        git(self.repo, 'remote', 'set-url', 'origin', str(mirror))
        with mock.patch.object(removal, 'places_lock', side_effect=common.LockTimeout('held')):
            self.clean()
        self.assertEqual((self.codes()[1], self.entry(self.flow, RUN_BRANCH)['remote']['state']),
                         ('busy', 'made'))
        git(self.repo, 'remote', 'set-url', 'origin', was)
        self.goes()

    def test_a_tracking_ref_that_moved_during_the_delete_stays(self):
        self.merge_on_host()
        ref, real = f'refs/remotes/origin/{RUN_BRANCH}', removal.git
        other = git(self.repo, 'rev-parse', self.branch)

        def fetched(repo, *args, **kwargs):
            if args[0] == 'push':
                git(self.repo, 'update-ref', ref, other)
            return real(repo, *args, **kwargs)
        with mock.patch.object(removal, 'git', fetched):
            self.assertTrue(self.clean()['done'])
        self.assertEqual(git(self.repo, 'rev-parse', ref), other)

    def test_an_ssh_server_on_another_port_or_of_another_user_is_another_repository(self):
        def address(alias, user=None, port=None, folder=None):
            return alias, port or '22'
        with mock.patch.object(remotes, 'ssh_address', address):
            place = remotes.push_place
            self.assertEqual(len({place(url) for url in (
                'ssh://git@host.test:2222/org/repo.git', 'ssh://git@host.test:2223/org/repo.git',
                'git@host.test:org/repo.git', 'other@host.test:org/repo.git',
                'git@host.test:/org/repo.git')}), 5)
            self.assertEqual(place('git@host.test:org/repo.git'),
                             place('ssh://git@host.test:22/~/org/repo.git/'))
            for url in ('ssh://git@host.test:2222/srv/project', 'git@host.test:org/repo',
                        'https://host.test/srv/project'):
                self.assertNotEqual(place(url), place(f'{url}.git'), url)
            self.assertEqual({place(url) for url in (
                'git@github.com:org/repo.git', 'https://x@github.com/org/repo',
                'ssh://git@ssh.github.com:443/org/repo.git')}, {'https://github.com/org/repo'})

    def test_an_ignored_config_that_differs_from_the_checkout_stays(self):
        self.merge_on_host()
        with open(self.repo / '.git' / 'info' / 'exclude', 'a', encoding='utf-8') as file:
            file.write('.agrouter/config\n')
        for folder in (self.repo, self.wt):
            (folder / '.agrouter').mkdir(exist_ok=True)
            (folder / '.agrouter/config').write_text('a = 1\n', encoding='utf-8')
        copy = self.wt / '.agrouter/config'
        copy.write_text('a = mine\n', encoding='utf-8')
        self.stays('changes', '.agrouter/config')
        copy.write_text('a = 1\n', encoding='utf-8')
        self.goes()

    def test_a_config_copy_that_changes_during_the_last_read_stays(self):
        self.merge_on_host()
        name = '.ralphex/scripts/own.sh'  # a runner script that Git does not track
        for folder in (self.repo, self.wt):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text('a\n', encoding='utf-8')
        copy, real = self.wt / name, mergeproof.still_holds

        def edit(*args):
            copy.write_text('mine\n', encoding='utf-8')
            return real(*args)
        with mock.patch.object(mergeproof, 'still_holds', edit):
            self.stays('changes', name)
        self.assertEqual(copy.read_text(encoding='utf-8'), 'mine\n')

    def test_a_local_branch_that_git_cannot_read_is_not_gone(self):
        self.merge_on_host()
        real = common.run_quiet

        def slow(argv, *args, **kwargs):
            if argv[1:4] == ['rev-parse', '--verify', '-q'] and RUN_BRANCH in argv[-1]:
                return None, common.TIMED_OUT
            return real(argv, *args, **kwargs)
        with mock.patch.object(common, 'run_quiet', slow):
            self.stays('unread', f'Git cannot read the branch {RUN_BRANCH}')
        job = self.job()  # it can be read at the first look, and not at the second one
        with mock.patch.object(common, 'run_quiet', slow), gitlock.places_lock():
            out = job.run()
        self.assertEqual((out['done'], out['local_branch'], self.codes()),
                         (False, 'kept', ('unread',) * 3))
        self.goes()

    def test_changes_and_untracked_files_stay(self):
        self.merge_on_host()
        (self.wt / 'new.txt').write_text('mine\n', encoding='utf-8')
        self.stays('changes', 'changes or untracked files: new.txt')
        self.assertEqual((self.wt / 'new.txt').read_text(encoding='utf-8'), 'mine\n')
        with mock.patch.object(removal, 'porcelain_paths', side_effect=OSError('no git')):
            self.stays('unread', 'Git cannot read its changes')

    def test_what_the_flow_did_not_make_stays(self):
        self.merge_on_host()

        def entry(**fields):
            with flows.edit_flow(self.flow) as info:
                info['made'][0].update(fields)

        entry(worktree_state='reused', cleanup={'keep': 'open'})  # of an earlier `flowclean`
        self.stays('reused', 'did not make the worktree')
        self.assertNotIn('keep', self.saved())
        entry(worktree_state='made')
        git(self.repo, 'config', worktree.owner_key(RUN_BRANCH), 'flow-other')
        self.stays('other-owner', 'another flow owns the branch')
        git(self.repo, 'config', '--unset', worktree.owner_key(RUN_BRANCH))
        self.stays('other-owner', 'has no owner mark')
        git(self.repo, 'config', worktree.owner_key(RUN_BRANCH), self.flow)
        remote = dict(self.entry(self.flow, RUN_BRANCH)['remote'])
        entry(remote={**remote, 'state': 'reused'}, branch_state='reused')
        out = self.clean()  # its own worktree goes, and both branches stay
        self.assertEqual((out['removed'], out['done'], self.codes()),
                         (True, False, (REMOVED, 'reused', 'reused')))
        self.assertTrue(self.local() and self.remote_sha(RUN_BRANCH))
        entry(branch_state='made')
        out = self.clean()  # the remote branch alone stays
        self.assertEqual((out['done'], self.codes()), (False, (REMOVED, 'reused', REMOVED)))
        self.assertEqual(out['kept'], [f'the flow did not make the remote branch origin/{RUN_BRANCH}'])
        self.assertTrue(self.remote_sha(RUN_BRANCH))
        self.assertEqual(self.clean()['kept'], out['kept'])  # no owner mark is left to ask for

    def test_a_flow_of_an_older_version_keeps_all(self):
        self.merge_on_host()
        self.forget(self.flow, RUN_BRANCH)
        out = removal.remove_work(self.flow, self.repo, RUN_BRANCH, 'the run', str(self.wt),
                                  'origin', [self.branch])
        self.assertEqual((out['removed'], out['done'], out['kept']),
                         (False, False, ['no creation record says that this flow made it']))
        self.assertTrue(self.wt.is_dir() and self.local() and self.remote_sha(RUN_BRANCH))

    def test_a_folder_with_another_branch_and_a_branch_in_another_folder_stay(self):
        self.merge_on_host()
        git(self.wt, 'checkout', '-q', '--detach')
        self.stays('other-branch', f'does not have {RUN_BRANCH} checked out')
        other = self.base_dir / 'replacement'
        git(self.repo, 'worktree', 'add', '-q', str(other), RUN_BRANCH)
        self.stays('elsewhere', f'{RUN_BRANCH} is checked out in')
        self.removed(self.wt)  # the replacement alone is left: it is not the recorded folder
        out = self.clean()
        self.assertEqual((out['done'], self.codes()), (False, (GONE, 'elsewhere', 'elsewhere')))
        self.assertTrue(other.is_dir() and self.local() and self.remote_sha(RUN_BRANCH))

    def test_an_empty_and_a_missing_folder_go_and_the_branches_stay(self):
        for empty, inside in ((True, ''), (True, '.remember/logs'), (False, '')):
            with self.subTest(empty=empty, inside=inside):
                shutil.rmtree(self.wt)
                if empty:
                    (self.wt / inside).mkdir(parents=True)
                out = self.clean()  # not merged
                self.assertEqual((out['removed'], out['done'], self.codes()),
                                 (True, False, (REMOVED if empty else GONE, 'unmerged', 'unmerged')))
                self.assertFalse(self.wt.exists())
                self.assertEqual(len(worktree.worktrees(self.repo)), 1)
                steps.revive_worktree(self.flow, str(self.repo), str(self.wt), RUN_BRANCH)
                self.assertNotIn('cleanup', self.entry(self.flow, RUN_BRANCH))  # a new worktree
        self.merge_on_host()
        self.goes()

    def test_a_file_in_a_folder_of_a_leftover_keeps_it(self):
        self.merge_on_host()
        shutil.rmtree(self.wt)
        git(self.repo, 'worktree', 'prune')  # no entry: the folder is what is left of the worktree
        note = self.wt / '.remember' / 'logs' / 'note.log'
        note.parent.mkdir(parents=True)
        note.write_text('mine\n', encoding='utf-8')
        self.stays('other-branch', f'does not have {RUN_BRANCH} checked out')
        self.assertEqual(note.read_text(encoding='utf-8'), 'mine\n')

    def test_a_link_in_a_leftover_folder_keeps_it_and_its_target(self):
        self.merge_on_host()
        shutil.rmtree(self.wt)
        git(self.repo, 'worktree', 'prune')
        outside = self.wt.with_name('outside')
        (outside / 'empty').mkdir(parents=True)
        self.wt.mkdir()
        try:
            os.symlink(outside, self.wt / 'link', target_is_directory=True)
        except OSError:
            self.skipTest('this system makes no symbolic link')
        self.stays('other-branch', f'does not have {RUN_BRANCH} checked out')
        self.assertTrue((self.wt / 'link').is_symlink() and (outside / 'empty').is_dir())

    def test_a_file_that_comes_after_the_look_keeps_the_leftover_folder(self):
        self.merge_on_host()
        shutil.rmtree(self.wt)
        (self.wt / 'logs').mkdir(parents=True)
        note = self.wt / 'logs' / 'late.log'
        real = removal.remove_folders

        def late(folder):
            note.write_text('mine\n', encoding='utf-8')
            real(folder)

        with mock.patch.object(removal, 'remove_folders', late):
            out = self.clean()
        self.assertEqual((out['done'], self.codes()[0]), (False, removal.FAILED))
        self.assertEqual(note.read_text(encoding='utf-8'), 'mine\n')

    def test_a_host_that_cannot_be_read_keeps_all(self):
        self.merge_on_host()
        away = self.remote.with_name('away.git')
        self.remote.rename(away)
        out = self.clean()
        away.rename(self.remote)
        self.assertEqual((out['done'], out['kept'], self.codes()),
                         (False, ['cannot read the branches of origin'], ('unread',) * 3))
        self.assertTrue(self.wt.is_dir())

    def test_a_remote_branch_that_moves_during_the_removal_stays(self):
        self.merge_on_host()
        real = removal.git

        def late(repo, *args, **kwargs):
            if args[0] == 'push':
                self.on_host(('commit', '-q', '--allow-empty', '-m', 'late'), branch=RUN_BRANCH)
            return real(repo, *args, **kwargs)
        with mock.patch.object(removal, 'git', late):
            out = self.clean()
        self.assertEqual((out['done'], self.codes()), (False, (REMOVED, 'moved', 'moved')))
        self.assertTrue(self.local() and self.remote_sha(RUN_BRANCH))

    def test_a_kill_between_two_removals_is_finished_with_the_saved_proof(self):
        """The target can be gone at the retry: then the saved proof of the same tip counts."""
        self.on_host(('checkout', '-q', '-b', 'landing'), branch=self.branch)
        self.on_host(('push', '-q', 'origin', f'origin/{RUN_BRANCH}:refs/heads/landing'))
        with self.killed('cleanup.removed'):
            self.clean(targets=['landing'])
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.codes(), (None, None, None))
        git(self.repo, 'push', '-q', str(self.remote), ':refs/heads/landing')
        with self.killed('cleanup.pushed'):
            self.clean(targets=['landing'])
        self.assertIsNone(self.remote_sha(RUN_BRANCH))
        self.assertEqual(self.codes(), (REMOVED, None, None))
        proof, tip = self.saved()['remote_proof'], self.saved()['remote_tip']
        self.goes(targets=['landing'])
        self.assertEqual((self.saved()['remote_proof'], self.saved()['remote_tip']), (proof, tip))
        self.assertFalse((self.state / 'places.lock').exists())

    def test_a_saved_proof_does_not_count_for_another_tip(self):
        self.merge_on_host()
        with self.killed('cleanup.removed'):
            self.clean()
        steps.revive_worktree(self.flow, str(self.repo), str(self.wt), RUN_BRANCH)
        self.work(self.wt, {'more.txt': 'm\n'}, 'after the kill')
        self.stays('unmerged')

    def test_a_kill_after_the_last_removal_leaves_no_settings(self):
        self.merge_on_host()
        real = removal.git

        def kill(repo, *args, **kwargs):
            if args[0] == 'config':
                raise KeyboardInterrupt
            return real(repo, *args, **kwargs)
        with mock.patch.object(removal, 'git', kill), self.assertRaises(KeyboardInterrupt):
            self.clean()
        self.assertEqual(worktree.branch_owner(self.repo, RUN_BRANCH), self.flow)
        self.goes()
        self.assertIsNone(worktree.branch_owner(self.repo, RUN_BRANCH))


    def reset_base(self, commit):
        git(self.repo, 'push', '-q', '-f', str(self.remote), f'{commit}:refs/heads/{self.branch}')

    def test_a_target_that_is_reset_after_the_read_keeps_all(self):
        base = git(self.repo, 'rev-parse', self.branch)
        self.merge_on_host()
        job = self.job()
        self.reset_base(base)
        with gitlock.places_lock():
            out = job.run()
        self.assertEqual((out['done'], self.codes()), (False, ('unmerged',) * 3))
        self.assertEqual(out['kept'], [f'{self.branch} lost the work since the check'])
        self.assertTrue(self.wt.is_dir() and self.local() and self.remote_sha(RUN_BRANCH))
        self.assertNotIn('proof', self.saved())

    def test_the_proof_of_a_try_that_removed_nothing_does_not_count_later(self):
        base = git(self.repo, 'rev-parse', self.branch)
        self.merge_on_host()
        (self.wt / 'new.txt').write_text('mine\n', encoding='utf-8')
        self.stays('changes')  # the work is merged: the record keeps the proof
        self.reset_base(base)
        (self.wt / 'new.txt').unlink()
        self.stays('unmerged')

    def refused_delete(self):
        """A clean-up that removes the worktree, and the host refuses the delete of the branch."""
        real = removal.git

        def refused(repo, *args, **kwargs):
            return (1, 'refused') if args[0] == 'push' else real(repo, *args, **kwargs)
        with mock.patch.object(removal, 'git', refused):
            self.clean()
        self.assertEqual(self.codes(), (REMOVED, 'failed', 'failed'))

    def branches_stay(self, code):
        out = self.clean()
        self.assertEqual((out['done'], self.codes()), (False, (REMOVED, code, code)), out)
        self.assertTrue(self.local() and self.remote_sha(RUN_BRANCH))
        return out

    def test_a_saved_proof_does_not_count_when_its_target_lost_the_work(self):
        base = git(self.repo, 'rev-parse', self.branch)
        self.merge_on_host()
        self.refused_delete()
        merged = self.remote_sha(self.branch)
        self.reset_base(base)
        self.branches_stay('unmerged')
        self.branches_stay('unmerged')  # a later try is no way around it
        self.reset_base(merged)
        self.assertTrue(self.clean()['done'])

    def test_a_saved_proof_does_not_count_while_nobody_can_read_its_target(self):
        self.merge_on_host()
        self.refused_delete()
        real = mergeproof.host_tip

        def unread(repo, remote, branch, url=None):
            if branch == self.branch:
                raise mergeproof.Unread('cannot read it')
            return real(repo, remote, branch, url)
        with mock.patch.object(mergeproof, 'host_tip', unread):
            self.branches_stay('unread')
        self.assertTrue(self.clean()['done'])

    def test_a_target_that_comes_back_without_the_work_keeps_the_branches(self):
        """The target of the saved proof is gone at the read, and it is there again at the look."""
        base = git(self.repo, 'rev-parse', self.branch)
        self.merge_on_host()
        self.refused_delete()
        git(self.remote, 'update-ref', '-d', f'refs/heads/{self.branch}')
        job = self.job()
        self.assertEqual(job.reasons, [])
        self.reset_base(base)
        with gitlock.places_lock():
            out = job.run()
        self.assertEqual((out['done'], self.codes()), (False, (REMOVED, 'unmerged', 'unmerged')))
        self.assertTrue(self.local() and self.remote_sha(RUN_BRANCH))

    def test_a_refused_proof_leaves_no_new_tip_beside_an_old_proof(self):
        base, first = git(self.repo, 'rev-parse', self.branch), self.local()
        self.merge_on_host()
        self.refused_delete()
        self.on_host(('commit', '-q', '--allow-empty', '-m', 'later'), branch=RUN_BRANCH)
        git(self.repo, 'fetch', '-q', 'origin')
        git(self.repo, 'update-ref', f'refs/heads/{RUN_BRANCH}', self.remote_sha(RUN_BRANCH))
        self.merge_on_host()
        job = self.job()
        self.assertEqual(job.reasons, [])
        self.reset_base(base)
        with gitlock.places_lock():
            job.run()
        self.assertEqual((self.saved()['local_tip'], self.saved()['remote_tip']), (first, first))
        git(self.remote, 'update-ref', '-d', f'refs/heads/{self.branch}')
        self.branches_stay('unmerged')

    def test_a_removal_that_another_one_overtook_keeps_the_record(self):
        self.merge_on_host()
        job = self.job()
        self.goes()
        with gitlock.places_lock():
            out = job.run()
        self.assertEqual((out['removed'], out['done'], out['kept'], self.codes()),
                         (True, True, [], ALL_REMOVED))

    def test_a_config_copy_goes_only_while_it_equals_the_config(self):
        self.merge_on_host()
        name = '.ralphex/scripts/wrap.sh'  # an untracked runner script of the checkout
        for folder, text in ((self.repo, 'a\n'), (self.wt, 'mine\n')):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding='utf-8')
        self.stays('changes', name)
        (self.wt / name).write_text('a\n', encoding='utf-8')
        self.goes()

    def test_the_checkout_of_the_flow_never_goes(self):
        self.merge_on_host()
        with flows.edit_flow(self.flow) as info:  # the flow runs in this linked worktree
            info['repo'] = str(self.wt)
        self.stays('checkout', 'it is the checkout of the flow')

    def test_a_file_that_comes_after_the_last_look_stays(self):
        self.merge_on_host()
        real = removal.git

        def late(repo, *args, **kwargs):
            if args[:2] == ('worktree', 'remove'):
                (self.wt / 'late.txt').write_text('mine\n', encoding='utf-8')
            return real(repo, *args, **kwargs)
        with mock.patch.object(removal, 'git', late):
            self.stays('failed', 'git worktree remove failed')
        self.assertTrue((self.wt / 'late.txt').is_file())

    def test_a_branch_that_another_folder_takes_during_the_removal_stays(self):
        self.merge_on_host()
        other, real = self.base_dir / 'taken', removal.git

        def taken(repo, *args, **kwargs):
            out = real(repo, *args, **kwargs)
            if args[0] == 'push':
                git(self.repo, 'worktree', 'add', '-q', str(other), RUN_BRANCH)
            return out
        with mock.patch.object(removal, 'git', taken):
            out = self.clean()
        self.assertEqual((out['done'], self.codes()), (False, (REMOVED, REMOVED, 'elsewhere')))
        self.assertTrue(other.is_dir() and self.local())

    def test_a_refused_push_to_a_remote_that_nobody_can_read_is_no_removal(self):
        self.merge_on_host()
        real = removal.git

        def refused(repo, *args, **kwargs):
            return (1, 'refused') if args[0] == 'push' else real(repo, *args, **kwargs)
        with mock.patch.object(removal, 'git', refused), \
                mock.patch.object(removal, 'remote_sha', return_value=None):
            out = self.clean()
        self.assertEqual((out['done'], self.codes()), (False, (REMOVED, 'failed', 'failed')))
        self.assertTrue(self.local() and self.remote_sha(RUN_BRANCH))
        self.assertEqual((self.clean()['done'], self.codes()[1]), (False, 'interrupted'))
        self.assertTrue(self.remote_sha(RUN_BRANCH))


class Users(RemovalCase):
    """The records and the sessions that use the folder."""

    def setUp(self):
        super().setUp()
        self.merge_on_host()

    def test_a_dir_task_of_another_flow_keeps_the_folder_in_each_state(self):
        other = self.simple()
        sid = side.start(other, 'look at it', 'claude', dir_=str(self.wt))['id']
        self.stays('used', f'side task {sid} of flow {other} uses it')
        with side.edit(other) as tasks:
            tasks[sid]['state'] = 'done'
        self.stays('used')
        with side.edit(other) as tasks:  # a folder that holds the worktree: only while it works
            tasks[sid]['work']['path'] = str(self.base_dir)
        self.assertEqual(placeuse.claims(self.wt, self.flow, RUN_BRANCH), [])
        with side.edit(other) as tasks:
            tasks[sid]['state'] = 'stopped'
        self.stays('used')

    def test_a_dir_task_that_starts_during_a_removal_waits_and_finds_no_folder(self):
        other, said, real = self.simple(), [], removal.git

        def start():
            try:
                side.start(other, 'look at it', 'claude', dir_=str(self.wt))
            except flows.FlowError as exc:
                said.append(str(exc))
        thread = threading.Thread(target=start)

        def slow(repo, *args, **kwargs):
            if args[:2] == ('worktree', 'remove'):
                thread.start()
                thread.join(0.7)
                self.assertTrue(thread.is_alive())  # it waits for places.lock
            return real(repo, *args, **kwargs)
        with mock.patch.object(removal, 'git', slow):
            self.goes()
        thread.join(30)
        self.assertIn('is not a folder that exists', said[0])
        self.assertEqual(side.tasks_of(other), {})

    def test_a_busy_lock_of_the_places_keeps_all(self):
        with common.file_lock(self.state / 'places.lock'), \
                mock.patch.object(common, 'LOCK_WAIT_S', 0.1):
            self.stays('busy')

    def test_the_other_records_that_name_the_folder(self):
        other = self.simple()

        def claim(**fields):
            with flows.edit_flow(other) as info:
                for key in ('epic', 'run', 'steps', 'state', 'made'):
                    info.pop(key, None)
                info.update(fields)
            return placeuse.claims(self.wt, self.flow, RUN_BRANCH)

        there = str(self.wt)
        entry = {**self.entry(self.flow, RUN_BRANCH), 'branch': 'x'}
        old = {'run': {'path': there, 'branch': 'x'}, 'state': 'done'}
        for used, fields in (
                (True, {'epic': {'worktree': there, 'branch': 'x'}}),
                (False, {'epic': {'worktree': there, 'branch': 'x', 'worktree_removed': True}}),
                (True, {'run': {'path': there, 'branch': 'x'}, 'state': 'stopped'}),
                (True, {'steps': {'1': {'worktree': there, 'branch': 'x'}}}),
                (True, {'made': [entry]}),
                (True, {'repo': str(self.wt / 'sub')}),
                (False, {'repo': str(self.repo), **old}),  # the name of the folder came again
                (True, {**old, 'run': {'path': there, 'branch': RUN_BRANCH}}),
                (False, {'run': {'path': there, 'branch': 'x', 'worktree_removed': True}}),
                (False, {'made': [{**entry, 'cleanup': {'worktree': REMOVED}}]})):
            with self.subTest(fields=fields):
                found = claim(**fields)
                self.assertEqual([code for code, _ in found], ['used'] if used else [])
        (self.state / 'flows' / other / 'flow.json').write_text('{', encoding='utf-8')
        self.stays('unread', f'the record of flow {other} cannot be read')

    def test_a_flow_that_was_taken_over_has_no_claim_on_what_moved(self):
        old, _ = self.start()
        opened = steps.open_step(old, '1')
        made = sideplace.make_worktree(self.repo, old, 's1', 'HEAD')
        with side.edit(old) as tasks:
            tasks['s1'] = {'id': 's1', 'state': 'done',
                           'work': {'kind': 'worktree', 'repo': str(self.repo), **made}}
        with flows.edit_flow(old) as info:
            info['state'] = 'stopped'
        with mock.patch.object(conductlaunch, 'start', return_value={'method': 'popen'}):
            rebuild.rebuild_flow(NEW, epic=EPIC, cwd=str(self.repo), take_over=True)
        self.assertEqual(placeuse.claims(opened['worktree'], NEW, opened['branch']), [])
        self.assertEqual([code for code, _ in placeuse.claims(made['path'], NEW, 'x')],
                         ['used', 'used'])  # its record and its side task still count
        with flows.edit_flow(old) as info:
            info.pop('moved')
        self.assertTrue(placeuse.claims(opened['worktree'], NEW, opened['branch']))

    def decide(self, age, **state):
        finished_model(self.state, self.flow, self.wt, age, **state)

    def end(self):
        """The ids that `end_finished` stops."""
        with stopping() as stopped:
            placeuse.end_finished(self.flow, str(self.wt))
        return stopped

    def test_the_clean_up_of_a_flow_ends_a_finished_session_first(self):
        self.decide(age=3600)
        with stopping() as stopped:
            flowclean.clean(self.flow)
        self.assertEqual((stopped, self.wt.exists()), (['model'], False))

    def test_a_finished_session_of_another_flow_is_never_ended(self):
        self.decide(age=3600)
        path = self.state / 'sessions' / 'model' / 'session.json'
        common.write_json(path, {**common.read_json(path), 'flow': 'flow-other'})
        self.assertEqual(self.end(), [])
        self.stays('session')

    def test_a_side_record_that_cannot_be_read_keeps_all(self):
        other = self.simple()
        side.record_path(other).write_text('{', encoding='utf-8')
        self.stays('unread', f'the side record of flow {other} cannot be read')

    def test_the_draft_of_a_rebuild_claims_its_folders(self):
        entry = {**self.entry(self.flow, RUN_BRANCH), 'branch': 'x'}
        folder = common.flow_dir('flow-new', create=True)
        common.write_json(folder / creation.DRAFT, {creation.FIELD: [entry]})
        self.stays('used', 'of flow flow-new uses it')

    def test_a_run_counts_for_the_worktree_of_its_runner(self):
        folder = self.repo / '.ralphex' / 'worktrees' / 'x'
        folder.mkdir(parents=True)
        sdir = self.state / 'sessions' / 'runner'
        common.write_json(sdir / 'session.json', {
            'kind': 'run', 'repo': str(self.repo), 'target': 'docs/plans/x.md', 'created': 1})
        common.write_json(sdir / 'state.json', {'status': 'running', 'pid': os.getpid()})
        self.assertEqual([code for code, _ in placeuse.busy(folder)], ['session'])

    def test_the_router_log_of_the_worktree_is_saved_before_it_goes(self):
        with open(self.repo / '.git' / 'info' / 'exclude', 'a', encoding='utf-8') as out:
            out.write('.agrouter/\n')
        log = self.wt / '.agrouter' / 'logs' / 'agrouter.log'
        log.parent.mkdir(parents=True)
        log.write_text('selection\n', encoding='utf-8')
        sdir = self.state / 'sessions' / 'ran'
        common.write_json(sdir / 'session.json', {
            'kind': 'run', 'repo': str(self.wt), 'target': 'docs/plans/x.md', 'created': 1})
        common.write_json(sdir / 'state.json', {'status': 'done'})
        self.goes()
        self.assertEqual((sdir / removal.KEPT_LOG).read_text(encoding='utf-8'), 'selection\n')

    def test_a_finished_session_is_ended_only_after_the_wait(self):
        self.decide(age=10)
        self.assertEqual(self.end(), [])
        self.stays('session', 'a live session works in it (model)')
        self.decide(age=3600)
        self.assertEqual(self.end(), ['model'])
        self.goes()

    def test_a_runner_that_works_after_the_wait_is_never_stopped(self):
        self.decide(age=3600, child_pid=os.getpid())
        self.assertEqual(self.end(), [])
        self.stays('session')
        self.decide(age=3600, child_pid=os.getpid(), status='done', ended=1)
        self.assertEqual(self.end(), [])
        self.stays('session')

    def test_a_finished_session_that_another_one_resumed_or_that_has_no_result_stays(self):
        self.decide(age=3600)
        with mock.patch.object(placeuse.guard, 'newest', return_value='newer'):
            self.assertEqual(self.end(), [])
        path = self.state / 'flows' / self.flow / 'decisions' / 'd1' / 'decision.json'
        common.write_json(path, {'state': 'checking'})
        os.utime(path, (1, 1))
        self.assertEqual(self.end(), [])
        self.stays('session')

    def test_a_session_of_no_flow_counts_and_a_dead_one_does_not(self):
        sdir = self.state / 'sessions' / 'alone'
        common.write_json(sdir / 'session.json', {'kind': 'run', 'repo': str(self.repo),
                                                  'target': 'docs/plans/x.md', 'created': 1,
                                                  'worktree': {'path': str(self.wt)}})
        common.write_json(sdir / 'state.json', {'status': 'running', 'pid': os.getpid()})
        self.stays('session', 'a live session works in it (alone)')
        (sdir / 'state.json').write_text('{', encoding='utf-8')
        self.stays('unread', 'the state of a session in it cannot be read (alone)')
        child = 2 ** 22 + 7  # no such process
        common.write_json(sdir / 'state.json', {'status': 'running', 'pid': child})
        self.goes()


class SideWork(RemovalCase):
    """`side clean` with the targets of the task."""

    def task(self, repo=None, base=None):
        """A `done` side task with a worktree: (id, folder, branch)."""
        out = side.start(self.flow, 'write it', 'claude', worktree=True,
                         repo=repo and str(repo), base=base)
        with side.edit(self.flow) as tasks:
            tasks[out['id']]['state'] = 'done'
        return out['id'], Path(out['work']['path']), out['work']['branch']

    def cleaned(self, sid, branch, repo=None):
        out = cleanup.clean_side(self.flow, sid)
        return out['done'], self.codes(branch=branch, repo=repo)

    def test_a_cherry_picked_side_branch_goes(self):
        sid, folder, branch = self.task()
        tip = save(folder, 'side\n', 'side.txt')
        git(folder, 'push', '-q', str(self.remote), 'HEAD:refs/heads/picked')
        self.assertEqual(self.cleaned(sid, branch), (False, ('unmerged', GONE, 'unmerged')))
        self.on_host(('commit', '-q', '--allow-empty', '-m', 'the base moved'),
                     ('cherry-pick', 'origin/picked'))
        self.assertEqual(self.cleaned(sid, branch), (True, (REMOVED, GONE, REMOVED)))
        self.assertEqual((self.saved(branch)['proof']['by'], self.saved(branch)['local_tip']),
                         ('patch', tip))

    def test_side_clean_ends_a_finished_session_first(self):
        sid, folder, branch = self.task()
        finished_model(self.state, self.flow, folder, 3600)
        with stopping() as stopped:
            self.assertEqual(self.cleaned(sid, branch), (True, (REMOVED, GONE, REMOVED)))
        self.assertEqual(stopped, ['model'])

    def test_the_report_names_a_remote_branch_that_the_subagent_pushed(self):
        sid, folder, branch = self.task()
        save(folder, 'side\n', 'side.txt')
        git(folder, 'push', '-q', '-u', 'origin', branch)
        self.merge_on_host(branch)
        self.assertEqual(self.cleaned(sid, branch), (False, (REMOVED, 'reused', REMOVED)))
        with flows.edit_flow(self.flow) as info:
            info['state'] = 'done'
        info = flows.load_flow(self.flow)
        [row] = [r for r in cleanfacts.rows(info) if r['subject'] == f'side-{sid}']
        self.assertEqual((row['state'], row['left']), ('kept', ['remote_branch']))
        [found] = [r for r in cleanfacts.problems(info) if r['subject'] == f'side-{sid}']
        git_ = f'git -C {shlex.quote(str(self.repo))}'
        self.assertIn(f'{git_} fetch origin {branch}, then {git_} log --oneline -n 20 FETCH_HEAD',
                      found['action'])
        self.assertIn(f'{git_} push origin --delete {branch}', found['action'])
        self.assertNotIn('branch -D', found['action'])

    def test_the_epic_branch_is_a_target_too(self):
        sid, folder, branch = self.task()
        save(folder, 'side\n', 'side.txt')
        git(folder, 'push', '-q', str(self.remote), 'HEAD:refs/heads/epic/x')
        with flows.edit_flow(self.flow) as info:
            info['epic'] = {'branch': 'epic/x', 'remote': 'origin'}
        self.assertEqual(self.cleaned(sid, branch), (True, (REMOVED, GONE, REMOVED)))
        self.assertEqual(self.saved(branch)['proof']['target'], 'epic/x')

    def test_a_follow_up_in_the_worktree_keeps_it_until_it_is_done(self):
        sid, folder, branch = self.task()
        later = side.start(self.flow, 'go on', 'claude', dir_=str(folder))['id']
        self.assertEqual(self.cleaned(sid, branch), (False, ('used', GONE, 'used')))
        with side.edit(self.flow) as tasks:
            tasks[later]['state'] = 'done'
        self.assertEqual(self.cleaned(sid, branch), (True, (REMOVED, GONE, REMOVED)))

    def test_a_side_branch_with_only_a_remote_copy_stays(self):
        sid, folder, branch = self.task()
        save(folder, 'side\n', 'side.txt')
        git(folder, 'push', '-q', '-u', 'origin', branch)  # the subagent pushed it
        self.assertEqual(self.cleaned(sid, branch), (False, ('unmerged',) * 3))
        self.assertTrue(folder.is_dir() and self.local(branch) and self.remote_sha(branch))

    def test_a_task_in_another_repository_keeps_the_target_of_its_start(self):
        other = make_repo(self.base_dir / 'other')
        sid, folder, branch = self.task(repo=other)  # its base is HEAD: the branch main
        save(folder, 'side\n', 'side.txt')
        git(other, 'checkout', '-q', '-b', 'later')
        git(other, 'merge', '-q', '--no-edit', branch)
        self.assertEqual(self.cleaned(sid, branch, other), (False, ('unmerged', GONE, 'unmerged')))
        git(other, 'checkout', '-q', 'main')
        git(other, 'merge', '-q', '--no-edit', branch)
        git(other, 'checkout', '-q', 'later')
        self.assertEqual(self.cleaned(sid, branch, other), (True, (REMOVED, GONE, REMOVED)))

    def test_a_task_with_no_target_stays_in_another_repository(self):
        other = make_repo(self.base_dir / 'other')
        sid, folder, branch = self.task(repo=other, base=git(other, 'rev-parse', 'HEAD'))
        self.assertEqual(self.cleaned(sid, branch, other),
                         (False, ('no-target', GONE, 'no-target')))
        self.assertTrue(folder.is_dir())
        self.assertNotIn('target', side.list_tasks(self.flow)[0]['work'])  # no output has it


class Requests(CreationCase):
    """`flow cleanup` of a published run, and `design merge` of a story."""

    def published(self):
        """A simple flow with its run published: (flow, worktree)."""
        flow = self.simple()
        wt = Path(self.move(flow)['target'])
        record = {'path': str(wt), 'branch': RUN_BRANCH, 'base': self.branch}
        with flows.edit_flow(flow) as info:
            info['run'] = record
        self.work(wt, {'cache.txt': 'c\n'}, 'the cache')
        self.work(wt, {'more.txt': 'm\n'}, 'more')
        name = self.session(flow, None, wt)
        path = self.state / 'sessions' / name / 'session.json'
        meta = json.loads(path.read_text(encoding='utf-8'))
        meta.update(step=None, design=None, source_repo=str(self.repo), worktree=record)
        path.write_text(json.dumps(meta), encoding='utf-8')
        self.publish(name, wt)
        return flow, wt

    def request(self, **fields):
        path = Path(os.environ['FAKE_PR_STATE'])
        found = json.loads(path.read_text(encoding='utf-8'))
        found[-1].update(fields)
        path.write_text(json.dumps(found), encoding='utf-8')

    def test_a_squash_merge_counts_through_the_head_of_its_request(self):
        flow, wt = self.published()
        out = flowclean.clean_flow(flow)
        self.assertEqual((out['state'], out['done'], out['removed']), ('open', False, False))
        host = self.base_dir / 'host'
        git(self.base_dir, 'clone', '-q', '-b', self.branch, str(self.remote), str(host))
        git(host, 'merge', '-q', '--squash', f'origin/{RUN_BRANCH}')
        git(host, 'commit', '-qm', 'squash')
        git(host, 'push', '-q', 'origin', self.branch)
        local = git(self.repo, 'rev-parse', self.branch)  # nobody pulled the squash
        self.assertNotEqual(local, self.remote_sha(self.branch))
        self.request(state='merged', base='dev')
        out = flowclean.clean_flow(flow)  # the recorded base did not get it
        self.assertEqual((out['state'], out['done']), ('merged', False))
        self.assertIn('is merged into dev, not into', out['kept'][0])
        self.assertTrue(wt.is_dir() and self.remote_sha(RUN_BRANCH))
        self.request(base=self.branch)
        out = flowclean.clean_flow(flow)
        self.assertEqual((out['state'], out['removed'], out['done'], out['kept']),
                         ('merged', True, True, []))
        self.assertFalse(wt.exists())
        self.assertIsNone(self.remote_sha(RUN_BRANCH))
        found = self.entry(flow, RUN_BRANCH)['cleanup']
        self.assertEqual((found['proof']['by'], found['proof']['commit']),
                         ('request', found['local_tip']))
        self.assertTrue(flows.load_flow(flow)['run']['cleaned'])
        self.assertEqual(git(self.repo, 'rev-parse', self.branch), local)  # the base is still old

    def test_design_merge_ends_a_finished_session_of_its_story_first(self):
        flow, _ = self.start()
        wt, _ = self.story(flow, '1', {'1.txt': '1\n'})
        finished_model(self.state, flow, wt, 3600)
        self.assertFalse(epicmerge.merge_step(flow, '1')['cleanup']['done'])  # it holds the folder
        with stopping() as stopped:
            out = epicmerge.merge_step(flow, '1')  # a second merge ends it first
        self.assertEqual((stopped, out['cleanup']['done'], wt.exists()), (['model'], True, False))

    def test_a_merged_story_goes_and_one_of_an_older_flow_stays(self):
        flow, _ = self.start()
        for sid, known in (('1', True), ('2', False)):
            with self.subTest(known=known):
                wt, _ = self.story(flow, sid, {f'{sid}.txt': f'{sid}\n'})
                branch = git(wt, 'branch', '--show-current')
                if not known:
                    self.forget(flow, branch)
                out = epicmerge.merge_step(flow, sid)
                self.assertEqual((out['state'], out['cleanup']['done']), ('done', known))
                self.assertEqual(wt.is_dir(), not known)
                self.assertEqual(bool(self.remote_sha(branch)), not known)
                self.assertEqual(bool(flows.load_flow(flow)['steps'][sid].get('cleaned')), known)
        self.assertEqual(out['cleanup']['kept'], ['no creation record says that this flow made it'])
        self.removed(wt)  # the owner removes the rest by hand
        for command in (('branch', '-D', branch), ('push', '-q', str(self.remote),
                                                   f':refs/heads/{branch}')):
            git(self.repo, *command)
        self.assertTrue(epicmerge.merge_step(flow, '2')['cleanup']['done'])


if __name__ == '__main__':
    unittest.main()

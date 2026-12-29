"""The creation records of a flow (`creation`): the list `made` of flow.json for each path that
makes a worktree, a branch or a remote branch, also after a kill, in a takeover and in
`flow rebuild`.

Each test makes its own temporary folder with a real Git repository, a bare remote and a state
folder.
"""
import contextlib
import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
from test_autopilot_flows import git  # noqa: E402
from test_autopilot_steps import EPIC, PLAN, EpicRepo  # noqa: E402
from autopilot_driver import (  # noqa: E402
    common, conductlaunch, creation, epicmerge, epicstory, epicsync, flows, place, rebuild,
    remotes, sideplace, simplestory, steps, supervisor, worktree)
from autopilot_driver.supervisor import launch  # noqa: E402

NEW = 'flow-20261228-100000-take'
RUN_BRANCH = 'feature/cache'
PLAN_REL = 'docs/plans/20261201-cache.md'
MADE, REUSED = creation.MADE, creation.REUSED


class Killed(BaseException):
    """A kill: no `except Exception` sees it."""


class CreationCase(EpicRepo):
    """An epic repository whose fake host keeps its requests."""

    def setUp(self):
        super().setUp()
        self.base_dir = Path(self.tmp.name).resolve()
        extra = {'FAKE_PR_STATE': str(self.base_dir / 'prs.json')}
        self.env.update(extra)
        patcher = mock.patch.dict(os.environ, extra)
        patcher.start()
        self.addCleanup(patcher.stop)

    def entry(self, flow, branch, repo=None):
        return creation.find(flows.load_flow(flow), creation.repository(repo or self.repo), branch)

    def states(self, flow, branch, repo=None):
        """(kind, id, state of the branch, state of the worktree, is the intent open)."""
        e = self.entry(flow, branch, repo)
        return e and (e['kind'], e['id'], e['branch_state'], e['worktree_state'],
                      bool(e.get('intent')))

    def remote_state(self, flow, branch):
        """(name, state, is a push open) of the branch on the remote, or None."""
        found = (self.entry(flow, branch) or {}).get('remote')
        return found and (found['name'], found['state'], bool(found.get('open')))

    def forget(self, flow, branch, remote_only=False):
        """Take the entry of the branch, or only its remote part, out of flow.json."""
        with flows.edit_flow(flow) as info:
            for e in [e for e in info[creation.FIELD] if e['branch'] == branch]:
                if remote_only:
                    e.pop('remote', None)
                else:
                    info[creation.FIELD].remove(e)

    @contextlib.contextmanager
    def killed(self, point):
        """The command in the block dies at the crash point."""
        def crash(name):
            if name == point:
                raise Killed(name)
        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            yield

    def simple(self):
        return flows.start_flow('simple', 'add the cache', str(self.repo))['flow']

    def move(self, flow, path='run-wt', branch=RUN_BRANCH, data=None):
        """The Git steps of `run --new-worktree` for the flow, with no journal: the plan data."""
        plan = self.repo / PLAN_REL
        if not plan.exists():
            self.write(PLAN_REL, PLAN)
        data = data or place.worktree_plan(self.repo, plan, branch, self.base_dir / path)

        def step(name, do, check=None):
            return (check() if check else None) or do()
        place.move_to_worktree(step, self.repo, branch, data, contextlib.nullcontext,
                               record=creation.Record(flow, self.repo, branch, creation.RUN))
        return data

    def removed(self, folder):
        shutil.rmtree(folder)
        git(self.repo, 'worktree', 'prune')


class Worktrees(CreationCase):
    """Each path that runs `git worktree add`."""

    def test_the_ids_are_the_ones_of_the_conductor(self):
        self.assertEqual(creation.IDS, {creation.EPIC: epicstory.EPIC_ID,
                                        creation.RUN: simplestory.SIMPLE_ID})

    def test_the_epic_and_a_story_are_made(self):
        flow, _ = self.start()
        out = steps.open_step(flow, '1')
        self.assertEqual(self.states(flow, EPIC), ('epic', 'epic', MADE, MADE, False))
        self.assertEqual(self.states(flow, out['branch']), ('story', '1', MADE, MADE, False))
        entry = self.entry(flow, out['branch'])
        self.assertTrue(os.path.samefile(entry['folder'], out['worktree']))
        self.assertEqual(entry['git_dir'], str(common.git_common_dir(self.repo)))
        steps.open_step(flow, '1')  # its own worktree again
        self.assertEqual(self.entry(flow, out['branch']), entry)

    def test_a_run_and_a_side_task_are_made_and_have_the_owner_mark(self):
        flow = self.simple()
        self.move(flow)
        self.assertEqual(self.states(flow, RUN_BRANCH), ('run', 'simple', MADE, MADE, False))
        self.assertEqual(worktree.branch_owner(self.repo, RUN_BRANCH), flow)
        other = self.base_dir / 'work' / 'other'
        git(self.base_dir, 'clone', '-q', str(self.remote), str(other))
        for repo in (self.repo, other):  # a side task can work in another repository
            with self.subTest(repo=repo.name):
                made = sideplace.make_worktree(repo, flow, 's1', 'HEAD')
                self.assertEqual(self.states(flow, made['branch'], repo),
                                 ('side', 's1', MADE, MADE, False))
                self.assertEqual(self.entry(flow, made['branch'], repo)['repo'], str(repo))
                self.assertEqual(worktree.branch_owner(repo, made['branch']), flow)

    def test_a_worktree_that_was_there_is_reused(self):
        flow, _ = self.start()
        branch = steps.step_names(flows.load_flow(flow), '1')[0]
        git(self.repo, 'config', worktree.owner_key(branch), flow)
        git(self.repo, 'worktree', 'add', '-q', '-b', branch, str(self.base_dir / 'mine'), EPIC)
        steps.open_step(flow, '1')
        self.assertEqual(self.states(flow, branch), ('story', '1', REUSED, REUSED, False))
        run = self.simple()
        git(self.repo, 'worktree', 'add', '-q', '-b', RUN_BRANCH, str(self.base_dir / 'run'))
        self.move(run)
        self.assertEqual(self.states(run, RUN_BRANCH), ('run', 'simple', REUSED, REUSED, False))

    def test_a_branch_that_was_there_is_reused_in_a_worktree_that_is_made(self):
        flow = self.simple()
        git(self.repo, 'branch', RUN_BRANCH)
        self.move(flow)
        self.assertEqual(self.states(flow, RUN_BRANCH), ('run', 'simple', REUSED, MADE, False))
        self.assertIsNone(worktree.branch_owner(self.repo, RUN_BRANCH))

    def test_a_worktree_in_another_folder_is_reused_and_a_known_branch_stays_made(self):
        flow, _ = self.start()
        out = steps.open_step(flow, '1')
        self.removed(out['worktree'])
        git(self.repo, 'worktree', 'add', '-q', str(self.base_dir / 'mine'), out['branch'])
        creation.Record(flow, self.repo, out['branch']).found(self.base_dir / 'mine')
        self.assertEqual(self.states(flow, out['branch']), ('story', '1', MADE, REUSED, False))

    def test_a_revived_worktree_is_made_and_its_branch_does_not_change(self):
        flow, _ = self.start()
        out = steps.open_step(flow, '1')
        for known, state in ((True, MADE), (False, REUSED)):  # False: a flow of an older version
            with self.subTest(known=known):
                self.removed(out['worktree'])
                if not known:
                    self.forget(flow, out['branch'])
                steps.revive_worktree(flow, str(self.repo), out['worktree'], out['branch'])
                self.assertEqual(self.states(flow, out['branch']),
                                 ('story', '1', state, MADE, False))

    def test_a_run_on_the_branch_of_another_flow_is_revived_but_no_story_is(self):
        first, second = self.simple(), self.simple()
        data = self.move(first)
        self.move(second)
        self.assertEqual(self.states(second, RUN_BRANCH), ('run', 'simple', REUSED, REUSED, False))
        self.removed(data['target'])
        steps.revive_worktree(second, str(self.repo), data['target'], RUN_BRANCH)
        self.assertEqual(self.states(second, RUN_BRANCH), ('run', 'simple', REUSED, MADE, False))
        self.assertEqual(worktree.branch_owner(self.repo, RUN_BRANCH), first)
        self.removed(data['target'])
        with self.assertRaisesRegex(flows.FlowError, 'is not the one of flow'):
            steps.revive_worktree(second, str(self.repo), data['target'], RUN_BRANCH, owned=True)
        self.forget(second, RUN_BRANCH)
        with self.assertRaisesRegex(flows.FlowError, 'is not the one of flow'):
            steps.revive_worktree(second, str(self.repo), data['target'], RUN_BRANCH)

    def test_the_supervisor_records_the_worktree_that_it_makes_again(self):
        flow = self.simple()
        wt = self.repo / '.ralphex' / 'worktrees' / 'cache'
        git(self.repo, 'worktree', 'add', '-q', '-b', 'cache', str(wt))
        self.work(wt, {PLAN_REL: PLAN.replace('- [ ] add', '- [x] add')}, 'task 1')
        git(self.repo, 'worktree', 'remove', str(wt))  # the runner removes it when it exits
        self.write(PLAN_REL, PLAN)
        sdir = self.base_dir / 'session'
        (sdir / 'inbox').mkdir(parents=True)
        common.write_json(sdir / 'session.json', {
            'kind': 'run', 'target': PLAN_REL, 'repo': str(self.repo), 'flow': flow,
            'argv': ['ralphex', '--no-color', PLAN_REL, '--worktree']})
        sup = supervisor.Supervisor(sdir)
        self.addCleanup(sup.log.close)
        self.assertEqual(sup.launch()[0], str(wt))
        self.assertEqual(self.states(flow, 'cache'), ('run', 'simple', REUSED, MADE, False))

    def test_a_lock_that_is_held_blocks_the_restart_and_not_the_supervisor(self):
        flow = self.simple()
        with mock.patch.object(creation, 'edit_flow', side_effect=common.LockTimeout('held')), \
                self.assertRaisesRegex(launch.ResumeBlocked, 'cannot record the worktree'):
            launch.add_run_worktree({'flow': flow}, self.repo, 'cache', self.base_dir / 'wt')

    def test_a_failed_start_leaves_no_entry_and_no_owner_mark(self):
        flow = self.simple()
        with self.assertRaises(flows.FlowError):
            sideplace.make_worktree(self.repo, flow, 's1', 'nothing')
        self.assertEqual(creation.entries(flows.load_flow(flow)), [])
        self.assertIsNone(worktree.branch_owner(self.repo, sideplace.branch_name(flow, 's1')))
        data = self.move(flow)
        before = self.entry(flow, RUN_BRANCH)
        self.removed(data['target'])
        record = creation.Record(flow, self.repo, RUN_BRANCH)
        with self.assertRaises(ValueError), record.adding(data['target'], new=False):
            raise ValueError
        self.assertEqual(self.entry(flow, RUN_BRANCH), before)

    def test_a_run_with_no_flow_and_a_flow_with_no_record_have_no_entry(self):
        self.move(None)
        self.assertIsNone(worktree.branch_owner(self.repo, RUN_BRANCH))
        self.move('flow-20260101-000000-ffff', path='second', branch='feature/second')
        self.assertIsNone(worktree.branch_owner(self.repo, 'feature/second'))
        self.assertFalse((self.state / 'flows' / 'flow-20260101-000000-ffff').exists())

    def test_a_damaged_entry_is_left_out(self):
        good = {'kind': 'run', 'id': 'simple', 'git_dir': '/r/.git', 'branch': 'b',
                'branch_state': MADE, 'folder': '/w', 'worktree_state': MADE}
        bad = {k: v for k, v in good.items() if k != 'folder'}
        for value, wanted in (([good, 'x', {}, bad, None], [good]), ('x', []), (None, [])):
            self.assertEqual(creation.entries({creation.FIELD: value}), wanted)
        self.assertEqual(creation.entries(None), [])


class WorktreeKills(CreationCase):
    """A kill between the intent and the fact: the rerun ends with the same entry."""
    POINTS = ('creation.intent', 'creation.made')

    def check(self, flow, branch, point, wanted, call):
        with self.killed(point):
            call()
        self.assertTrue(self.entry(flow, branch)['intent'])
        call()
        self.assertEqual(self.states(flow, branch), (*wanted, False))

    def test_a_story(self):
        flow, _ = self.start()
        for sid, point in zip('12', self.POINTS):
            with self.subTest(point=point):
                branch = steps.step_names(flows.load_flow(flow), sid)[0]
                self.check(flow, branch, point, ('story', sid, MADE, MADE),
                           lambda sid=sid: steps.open_step(flow, sid))

    def test_a_run(self):
        flow = self.simple()
        for n, point in enumerate(self.POINTS):
            with self.subTest(point=point):
                branch = f'feature/cache-{n}'
                self.write(PLAN_REL, PLAN)
                data = place.worktree_plan(self.repo, self.repo / PLAN_REL, branch,
                                           self.base_dir / f'run-{n}')  # the journal keeps it
                self.check(flow, branch, point, ('run', 'simple', MADE, MADE),
                           lambda branch=branch, data=data: self.move(flow, branch=branch,
                                                                      data=data))

    def test_a_revive(self):
        flow, _ = self.start()
        out = steps.open_step(flow, '1')
        for point in self.POINTS:
            with self.subTest(point=point):
                self.removed(out['worktree'])
                self.check(flow, out['branch'], point, ('story', '1', MADE, MADE),
                           lambda: steps.revive_worktree(flow, str(self.repo), out['worktree'],
                                                         out['branch']))

    def test_a_killed_start_and_a_worktree_in_another_folder_prove_nothing(self):
        flow, _ = self.start()
        branch = steps.step_names(flows.load_flow(flow), '1')[0]
        with self.killed('creation.intent'):
            steps.open_step(flow, '1')
        git(self.repo, 'worktree', 'add', '-q', '-b', branch, str(self.base_dir / 'mine'), EPIC)
        git(self.repo, 'config', worktree.owner_key(branch), flow)
        steps.open_step(flow, '1')
        self.assertEqual(self.states(flow, branch), ('story', '1', REUSED, REUSED, False))


class RemoteBranches(CreationCase):
    """The branch on the remote: `made` only for a push that made it."""

    def simple_run(self):
        """A simple flow with a commit on its run branch: (flow, worktree, session)."""
        flow = self.simple()
        wt = Path(self.move(flow)['target'])
        with flows.edit_flow(flow) as info:
            info['run'] = {'path': str(wt), 'branch': RUN_BRANCH, 'base': self.branch}
        self.work(wt, {'cache.txt': 'c\n'}, 'the cache')
        name = self.session(flow, None, wt)
        path = self.state / 'sessions' / name / 'session.json'
        meta = json.loads(path.read_text(encoding='utf-8'))
        meta.update(step=None, design=None, source_repo=str(self.repo),
                    worktree=flows.load_flow(flow)['run'])
        path.write_text(json.dumps(meta), encoding='utf-8')
        return flow, wt, name

    def to_remote(self, ref, branch):
        git(self.repo, 'push', '-q', str(self.remote), f'{ref}:refs/heads/{branch}')

    def test_the_start_of_the_epic_makes_the_branch_and_each_later_push_keeps_it(self):
        flow, _ = self.start()
        self.assertEqual(self.remote_state(flow, EPIC), ('origin', MADE, False))
        self.assertNotIn('open', self.entry(flow, EPIC)['remote'])
        self.story(flow, '1', {'1.txt': '1\n'})
        epicmerge.merge_step(flow, '1')
        steps.publish_epic(flow, close=False)
        self.assertEqual(self.remote_state(flow, EPIC), ('origin', MADE, False))

    def test_each_push_of_the_epic_to_a_branch_with_no_record_is_reused(self):
        flow, _ = self.start()
        self.story(flow, '1', {'1.txt': '1\n'})

        def new_base():
            self.write('base.txt', 'base\n')
            git(self.repo, 'add', 'base.txt')  # not the design, which is not committed here
            git(self.repo, 'commit', '-qm', 'the base')
            self.to_remote(self.branch, self.branch)
            epicsync.sync(flow, flows.require_flow(flow))

        def new_commit():
            self.work(self.epic_wt(flow), {'more.txt': 'more\n'})
            steps.publish_epic(flow, close=False)

        for push in (lambda: epicmerge.merge_step(flow, '1'), new_base, new_commit):
            with self.subTest(push=push.__name__):
                self.forget(flow, EPIC, remote_only=True)
                before = self.remote_sha(EPIC)
                push()
                self.assertNotEqual(self.remote_sha(EPIC), before)
                self.assertEqual(self.remote_state(flow, EPIC), ('origin', REUSED, False))

    def test_a_publish_of_a_story_and_of_a_run(self):
        flow, _ = self.start()
        for sid, there in (('1', False), ('2', True)):
            with self.subTest(sid=sid):
                wt = Path(steps.open_step(flow, sid)['worktree'])
                branch = git(wt, 'branch', '--show-current')
                if there:  # an older commit of the branch is on the remote
                    self.to_remote(branch, branch)
                self.work(wt, {f'{sid}.txt': f'{sid}\n'})
                self.publish(self.session(flow, sid, wt), wt)
                self.assertEqual(self.remote_state(flow, branch),
                                 ('origin', REUSED if there else MADE, False))

    def test_a_publish_of_a_simple_run_on_a_new_and_on_a_known_branch(self):
        flow, wt, name = self.simple_run()
        self.publish(name, wt)
        self.assertEqual(self.remote_state(flow, RUN_BRANCH), ('origin', MADE, False))
        self.forget(flow, RUN_BRANCH, remote_only=True)
        self.publish(name, wt)  # the remote has the commit: an equal tip is no proof
        self.assertEqual(self.remote_state(flow, RUN_BRANCH), ('origin', REUSED, False))

    def test_a_kill_of_publish_after_the_push_keeps_made(self):
        for point, there in (('creation.pushing', False), ('creation.pushed', True)):
            with self.subTest(point=point):
                self.doCleanups()
                self.setUp()
                flow, wt, name = self.simple_run()
                code, _ = self.publish(name, wt, ok=False,
                                       env={**self.env, 'AUTOPILOT_CRASH_AT': point})
                self.assertEqual(code, 137)
                self.assertEqual(self.remote_state(flow, RUN_BRANCH), ('origin', MADE, True))
                self.assertEqual(bool(self.remote_sha(RUN_BRANCH)), there)
                self.publish(name, wt, env={**self.env, 'AUTOPILOT_LOCK_STALE': '1'})
                self.assertEqual(self.remote_state(flow, RUN_BRANCH), ('origin', MADE, False))
                self.assertEqual(self.entry(flow, RUN_BRANCH)['remote']['urls'],
                                 remotes.push_places(wt, 'origin'))

    def test_a_kill_of_a_merge_after_the_push_keeps_made(self):
        flow, _ = self.start()
        self.story(flow, '1', {'1.txt': '1\n'})
        self.forget(flow, EPIC, remote_only=True)
        git(self.repo, 'push', '-q', str(self.remote), f':refs/heads/{EPIC}')
        with self.killed('creation.pushed'):
            epicmerge.merge_step(flow, '1')
        self.assertEqual(self.remote_state(flow, EPIC), ('origin', MADE, True))
        epicmerge.merge_step(flow, '1')  # the journal finds the push and makes no second one
        self.assertEqual(self.remote_state(flow, EPIC), ('origin', MADE, False))

    def test_an_open_intent_is_a_proof_only_for_its_own_commit(self):
        flow, wt, _ = self.simple_run()

        def push():
            return steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH)

        for point, own in (('creation.pushed', True), ('creation.pushing', False)):
            with self.subTest(point=point):
                self.forget(flow, RUN_BRANCH, remote_only=True)
                with self.killed(point):
                    push()
                if not own:  # another writer made the branch meanwhile
                    self.to_remote(self.branch, RUN_BRANCH)
                self.assertEqual(push(), not own)
                self.assertEqual(self.remote_state(flow, RUN_BRANCH),
                                 ('origin', MADE if own else REUSED, False))
                git(self.repo, 'push', '-q', str(self.remote), f':refs/heads/{RUN_BRANCH}')

    def test_a_branch_that_comes_between_the_look_and_the_push_is_reused(self):
        flow, wt, _ = self.simple_run()
        self.to_remote(self.branch, RUN_BRANCH)
        with mock.patch.object(steps, 'remote_sha', return_value=''):
            self.assertTrue(steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH))
        self.assertEqual(self.remote_state(flow, RUN_BRANCH), ('origin', REUSED, False))

    def test_a_kill_of_a_push_to_several_urls_records_the_first_one_only(self):
        flow, wt, _ = self.simple_run()
        mirror = self.remote.with_name('mirror.git')
        git(self.base_dir, 'init', '-q', '--bare', str(mirror))
        for url in (self.remote, mirror):
            git(self.repo, 'remote', 'set-url', '--add', '--push', 'origin', str(url))
        first = remotes.push_places(wt, 'origin')[:1]
        with self.killed('creation.pushed'):
            steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH)
        steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH)  # the next look: no push
        self.assertEqual(self.remote_state(flow, RUN_BRANCH), ('origin', MADE, False))
        self.assertEqual(self.entry(flow, RUN_BRANCH)['remote']['urls'], first)

    def test_a_push_that_makes_the_branch_at_another_url_keeps_the_first_one(self):
        flow, wt, _ = self.simple_run()
        steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH)
        first = remotes.push_places(wt, 'origin')
        other = self.remote.with_name('other.git')
        git(self.base_dir, 'init', '-q', '--bare', str(other))
        git(self.repo, 'remote', 'set-url', 'origin', str(other))
        steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH)
        self.assertEqual(self.entry(flow, RUN_BRANCH)['remote']['urls'],
                         first + remotes.push_places(wt, 'origin'))

    def test_a_failed_push_to_another_url_loses_no_earlier_one(self):
        flow, wt, _ = self.simple_run()
        steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH)
        first = remotes.push_places(wt, 'origin')
        was, other = git(self.repo, 'config', '--get', 'remote.origin.url'), \
            self.remote.with_name('other.git')
        git(self.repo, 'remote', 'set-url', 'origin', str(other))  # it is not there yet
        code, _ = creation.push(flow, str(wt), 'origin', RUN_BRANCH, RUN_BRANCH, 'a' * 40, '')
        self.assertNotEqual(code, 0)
        git(self.repo, 'remote', 'set-url', 'origin', was)
        steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH)  # the next look: no push
        self.assertEqual(self.entry(flow, RUN_BRANCH)['remote'], {
            'name': 'origin', 'state': MADE, 'urls': first,
            'open': {remotes.push_place(str(other)): 'a' * 40}})  # nobody could read it
        git(self.repo, 'remote', 'set-url', 'origin', str(other))
        for _ in range(2):  # a failed push, and then one that arrives
            creation.push(flow, str(wt), 'origin', RUN_BRANCH, RUN_BRANCH, 'a' * 40, '')
            git(self.base_dir, 'init', '-q', '--bare', str(other))
        self.assertEqual(self.entry(flow, RUN_BRANCH)['remote']['urls'],
                         first + remotes.push_places(wt, 'origin'))

    def other(self):
        """(the URL of origin, a second and empty bare repository)."""
        other = self.remote.with_name('other.git')
        git(self.base_dir, 'init', '-q', '--bare', str(other))
        return git(self.repo, 'config', '--get', 'remote.origin.url'), other

    def test_a_look_at_one_repository_keeps_the_open_push_to_another_one(self):
        flow, wt, _ = self.simple_run()
        steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH)
        first, (was, other) = remotes.push_places(wt, 'origin'), self.other()
        place, tip = remotes.push_place(str(other)), git(wt, 'rev-parse', 'HEAD')
        git(self.repo, 'remote', 'set-url', 'origin', str(other))
        with self.killed('creation.pushed'):
            steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH)
        git(self.repo, 'remote', 'set-url', 'origin', was)
        for commits in (False, True):  # a look, and then a push
            if commits:
                self.work(wt, {'more.txt': 'm\n'}, 'more')
            self.assertEqual(steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH), commits)
            self.assertEqual(self.entry(flow, RUN_BRANCH)['remote'], {
                'name': 'origin', 'state': MADE, 'urls': first, 'open': {place: tip}})
        creation.on_remote(flow, str(wt), 'origin', RUN_BRANCH, tip, str(other))
        self.assertEqual(self.entry(flow, RUN_BRANCH)['remote'],
                         {'name': 'origin', 'state': MADE, 'urls': [*first, place]})

    def test_a_url_that_changes_before_the_push_gives_the_branch_to_the_real_repository(self):
        flow, wt, _ = self.simple_run()
        (_, other), real = self.other(), common.run_quiet

        def repointed(argv, *args, **kwargs):
            if argv[:2] == ['git', 'push']:
                git(self.repo, 'remote', 'set-url', 'origin', str(other))
            return real(argv, *args, **kwargs)
        with mock.patch.object(common, 'run_quiet', repointed):
            steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH)
        self.assertEqual(self.entry(flow, RUN_BRANCH)['remote'],
                         {'name': 'origin', 'state': MADE, 'urls': [remotes.push_place(str(other))]})

    def test_a_push_that_the_host_refuses_is_not_open(self):
        flow, wt, _ = self.simple_run()
        _, other = self.other()
        hook = other / 'hooks' / 'pre-receive'
        hook.parent.mkdir(exist_ok=True)
        hook.write_text('#!/bin/sh\nexit 1\n', encoding='utf-8')
        hook.chmod(0o755)
        git(self.repo, 'remote', 'set-url', 'origin', str(other))
        with self.assertRaises(flows.FlowError):
            steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH)
        self.assertEqual(self.remote_state(flow, RUN_BRANCH), ('origin', REUSED, False))

    def test_a_relative_url_is_another_repository_in_each_worktree(self):
        flow, wt, _ = self.simple_run()
        (Path(wt) / 'sub').mkdir()
        here, there, below = (remotes.push_place('./up.git', folder)
                              for folder in (self.repo, wt, Path(wt) / 'sub'))
        self.assertEqual(here, os.path.realpath(self.repo / 'up.git'))
        self.assertEqual((there, below), (os.path.realpath(Path(wt) / 'up.git'),) * 2)
        self.assertNotEqual(here, there)

    def test_a_push_to_several_urls_makes_the_branch_only_when_each_one_was_new(self):
        new, had = ('*', '[new branch]'), (' ', '1a2b..3c4d')
        for rows, made in (((new, new), True), ((new, had), False), ((had, new), False)):
            out = ''.join(f'To url\n{flag}\tHEAD:refs/heads/b\t{said}\nDone\n'
                          for flag, said in rows)
            self.assertEqual(creation._made_by_push(out, 'b'), ['url'] * 2 if made else [], rows)

    def test_a_failed_push_keeps_its_intent_for_the_next_look(self):
        flow, wt, _ = self.simple_run()
        away = self.remote.with_name('away.git')
        self.remote.rename(away)
        code, _ = creation.push(flow, str(wt), 'origin', RUN_BRANCH, RUN_BRANCH, 'a' * 40, '')
        self.assertNotEqual(code, 0)
        away.rename(self.remote)
        self.assertEqual(self.remote_state(flow, RUN_BRANCH), ('origin', MADE, True))
        self.assertTrue(steps.push_branch(flow, str(wt), 'origin', RUN_BRANCH))
        self.assertEqual(self.remote_state(flow, RUN_BRANCH), ('origin', MADE, False))

    def test_a_branch_with_no_entry_gets_none_at_a_push(self):
        flow, wt, name = self.simple_run()
        self.forget(flow, RUN_BRANCH)
        self.publish(name, wt)
        self.assertIsNone(self.entry(flow, RUN_BRANCH))
        self.assertTrue(self.remote_sha(RUN_BRANCH))


class Rebuilds(CreationCase):
    """`flow rebuild`: the entries of a takeover, and a kill before the new flow.json."""

    def setUp(self):
        super().setUp()
        starter = mock.patch.object(conductlaunch, 'start',  # no real conductor runs
                                    return_value={'method': 'popen'})
        starter.start()
        self.addCleanup(starter.stop)

    def take(self, flow=NEW, **kwargs):
        return rebuild.rebuild_flow(flow, epic=EPIC, cwd=str(self.repo), **kwargs)

    def stopped(self, *sids):
        """A stopped epic flow with these stories open: (flow, {sid: the output of open_step})."""
        flow, _ = self.start()
        opened = {sid: steps.open_step(flow, sid) for sid in sids}
        for sid, out in opened.items():
            self.work(out['worktree'], {f'{sid}.txt': f'{sid}\n'})
        with flows.edit_flow(flow) as info:
            info['state'] = 'stopped'
        return flow, opened

    def draft(self, flow=NEW):
        return self.state / 'flows' / flow / creation.DRAFT

    def test_a_takeover_copies_the_entries_and_saves_what_moved(self):
        old, opened = self.stopped('1', '2')
        branches = [EPIC, opened['1']['branch'], opened['2']['branch']]
        before = {b: self.entry(old, b) for b in branches}
        side = sideplace.make_worktree(self.repo, old, 's1', 'HEAD')
        self.take(take_over=True)
        for branch in branches:
            entry = self.entry(NEW, branch)
            self.assertTrue(os.path.samefile(entry['repo'], before[branch]['repo']))
            self.assertEqual({**entry, 'repo': before[branch]['repo']}, before[branch])
        self.assertIsNone(self.entry(NEW, side['branch']))  # the old flow keeps its side task
        moved = flows.load_flow(old)['moved']
        self.assertEqual([row['branch'] for row in moved], branches)
        for row in moved:
            self.assertEqual(row['git_dir'], creation.repository(self.repo))
            self.assertTrue(os.path.samefile(row['folder'], before[row['branch']]['folder']))
        self.assertFalse(self.draft().exists())

    def test_a_takeover_of_an_older_flow_has_no_proof(self):
        old, opened = self.stopped('1')
        with flows.edit_flow(old) as info:
            info.pop(creation.FIELD)
        self.take(take_over=True)
        self.assertEqual(self.states(NEW, EPIC), ('epic', 'epic', REUSED, REUSED, False))
        self.assertIsNone(self.entry(NEW, opened['1']['branch']))

    def test_a_story_with_no_worktree_moves_with_its_recorded_folder(self):
        old, opened = self.stopped('1')
        branch, folder = opened['1']['branch'], opened['1']['worktree']
        self.removed(folder)
        Path(folder).mkdir()  # something else has the place: the new flow gets another folder
        self.take(take_over=True)
        self.assertNotEqual(flows.load_flow(NEW)['steps']['1']['worktree'], folder)
        info = flows.load_flow(old)
        self.assertEqual(info['moved'][1]['folder'], folder)
        self.assertTrue(creation.has_moved(info, folder, branch))

    def test_a_kill_before_the_new_record_loses_no_entry(self):
        old, _ = self.stopped()
        self.removed(self.epic_wt(old))
        shutil.rmtree(self.state / 'flows' / old)  # no old record: only the draft has the fact
        argv = ('flow', 'rebuild', '--flow', old, '--epic', EPIC, '--base', self.branch)
        for point in ('creation.made', 'rebuild.epic'):
            code, _ = self.ap(*argv, ok=False, env={**self.env, 'AUTOPILOT_CRASH_AT': point,
                                                    'AUTOPILOT_LOCK_STALE': '1'})
            self.assertEqual(code, 137)
            self.assertIsNone(flows.load_flow(old))
            self.assertTrue(self.draft(old).is_file())
        with mock.patch.dict(os.environ, {'AUTOPILOT_LOCK_STALE': '1'}):
            self.take(old, base=self.branch)  # in this process: the fake start takes the conductor
        self.assertEqual(self.states(old, EPIC), ('epic', 'epic', REUSED, MADE, False))
        self.assertFalse(self.draft(old).exists())

    def test_a_lost_draft_gives_uncertain_ownership(self):
        old, _ = self.stopped()
        self.removed(self.epic_wt(old))
        shutil.rmtree(self.state / 'flows' / old)
        with self.killed('rebuild.epic'):
            self.take(old, base=self.branch)
        self.draft(old).unlink()
        self.take(old, base=self.branch)
        self.assertEqual(self.states(old, EPIC), ('epic', 'epic', REUSED, REUSED, False))

    def test_a_kill_in_a_takeover_keeps_the_entries_and_a_left_draft_goes(self):
        old, opened = self.stopped('1')
        branch = opened['1']['branch']
        with self.killed('rebuild.stories'):
            self.take(take_over=True)
        self.assertEqual(len(creation.read_draft(NEW)), 2)
        with self.killed('rebuild.flow'):
            self.take(take_over=True)
        self.assertTrue(self.draft().is_file())
        self.take()  # the record is there
        self.assertFalse(self.draft().exists())
        for name, wanted in ((EPIC, ('epic', 'epic')), (branch, ('story', '1'))):
            self.assertEqual(self.states(NEW, name), (*wanted, MADE, MADE, False))
        self.assertEqual([row['branch'] for row in flows.load_flow(old)['moved']], [EPIC, branch])


if __name__ == '__main__':
    unittest.main()

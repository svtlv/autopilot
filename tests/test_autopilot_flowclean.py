"""The clean-up of one whole flow (`flowclean`): what goes before and after the merge of the final
request, what stays with its reason, and a requeue, a new question or a kill during a removal. And the
clean-up that the driver starts itself (`tidy`): before the final request opens and at each end.

Each test makes its own temporary folder with a real Git repository, a bare remote and a state
folder.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
import autopilot_route  # noqa: E402
from test_autopilot_creation import RUN_BRANCH, CreationCase, Killed  # noqa: E402
from test_autopilot_flows import git  # noqa: E402
from test_autopilot_mergeproof import RemovalCase, save  # noqa: E402
from test_autopilot_steps import EPIC  # noqa: E402
from autopilot_driver import (  # noqa: E402
    cli, common, conductepic, conductprompt, conductrec, creation, endpass, epicdirty, finalpr,
    flowclean, flowcmd, flowdone, flowend, flowreopen, flows, flowtext, prhost, questions, removal,
    report, side, steps, termreport)

URL = 'https://github.com/o/r/pull/11'


class CleanCase(CreationCase):
    on_host = RemovalCase.on_host

    def setUp(self):
        super().setUp()
        autopilot_route.no_router(self)  # `side.start` routes its brief

    def set(self, flow, **fields):
        with flows.edit_flow(flow) as info:
            info.update(fields)

    def request(self, state='open', branch=EPIC, base=None):
        """The final request on the fake host, as it is now. Its head stays when it ends."""
        Path(os.environ['FAKE_PR_STATE']).write_text(json.dumps([{
            'url': URL, 'head': branch, 'base': base or self.branch, 'draft': False, 'state': state,
            'oid': git(self.repo, 'rev-parse', branch)}]), encoding='utf-8')

    def side(self, flow, state='done', commit=True):
        """A side task with a worktree: (id, folder, branch)."""
        out = side.start(flow, 'write it', 'claude', worktree=True)
        if commit:
            save(out['work']['path'], f"{out['id']}\n", f"{out['id']}.txt")
        with side.edit(flow) as tasks:
            tasks[out['id']]['state'] = state
        return out['id'], Path(out['work']['path']), out['work']['branch']

    def rows(self, out):
        return {row['id']: (row['done'], row['code']) for row in out['results']}

    def local(self, branch):
        return git(self.repo, 'for-each-ref', '--format=%(objectname)', f'refs/heads/{branch}')

    def there(self, folder, branch):
        """(the worktree, the local branch, the remote branch): is each one there?"""
        return Path(folder).is_dir(), bool(self.local(branch)), bool(self.remote_sha(branch))

    def kept(self, flow, branch):
        return self.entry(flow, branch).get('cleanup', {}).get('keep')

    def problems(self):
        """{subject: action} of the problems of the clean-up in the report of the flow."""
        data = report.report_data(self.flow)
        found = {row['subject']: row['action'] for row in data['problems'] if row['class'] == 'cleanup'}
        self.assertLessEqual(set(found.values()), set(data['owner_actions']))
        return found

    def during(self, command, call):
        """Clean the flow, and start call in a thread while `git <command>` runs: it must wait for
        the end of the removal. Returns the result of the clean-up and what call said."""
        said, real = [], removal.git

        def late():
            try:
                call()
            except flows.FlowError as exc:
                said.append(str(exc))
        thread = threading.Thread(target=late)

        def slow(repo, *args, **kwargs):
            if args[:len(command)] == command and thread.ident is None:
                thread.start()
                thread.join(0.4)
                self.assertTrue(thread.is_alive())  # it waits for flow.lock
            return real(repo, *args, **kwargs)
        with mock.patch.object(removal, 'git', slow):
            out = flowclean.clean(self.flow)
        thread.join(30)
        self.assertFalse(thread.is_alive())
        return out, said


class EpicCase(CleanCase):
    """An epic with a merged story 1 whose worktree is still there."""

    def setUp(self):
        super().setUp()
        self.flow, _ = self.start()
        self.one = self.story_of('1')
        self.merge(self.one[1], '1')

    def story_of(self, sid):
        """A story with a pushed commit: (folder, branch)."""
        out = steps.open_step(self.flow, sid)
        self.work(out['worktree'], {f'{sid}.txt': f'{sid}\n'}, f'story {sid}')
        steps.push_branch(self.flow, out['worktree'], 'origin', out['branch'])
        return Path(out['worktree']), out['branch']

    def merge(self, branch, sid):
        """Merge the story into the epic, as `design merge` does before its clean-up."""
        wt = self.epic_wt(self.flow)
        git(wt, 'merge', '-q', '--no-ff', '--no-edit', branch)
        steps.push_branch(self.flow, str(wt), 'origin', EPIC)
        with flows.edit_flow(self.flow) as info:
            info['steps'][sid].update(state='done', merged_sha=git(wt, 'rev-parse', 'HEAD'))

    def end(self, state='open', **fields):
        """The flow is done, and its request has this state."""
        self.request(state)
        with flows.edit_flow(self.flow) as info:
            info['epic']['pr'] = URL
            info.update({'state': 'done', 'ends': 1, 'result': 'complete', **fields})

    def merged_on_host(self):
        """The owner squashed the request, and the host deleted the branch of the epic."""
        self.on_host(('merge', '-q', '--squash', f'origin/{EPIC}'), ('commit', '-qm', 'squash'))
        self.request('merged')
        git(self.repo, 'push', '-q', str(self.remote), f':refs/heads/{EPIC}')


class Epic(EpicCase):
    def test_the_end_leaves_the_epic_and_its_merge_removes_it(self):
        epic = self.epic_wt(self.flow)
        picked, picked_folder, picked_branch = self.side(self.flow)
        loose, loose_folder, loose_branch = self.side(self.flow)
        git(epic, 'cherry-pick', picked_branch)
        steps.push_branch(self.flow, str(epic), 'origin', EPIC)
        self.end()
        out = flowclean.clean(self.flow)
        self.assertIsNone(out['refused'])
        self.assertEqual(self.rows(out), {
            picked: (True, None), loose: (False, 'unmerged'), '1': (True, None),
            'epic': (False, 'request')})
        self.assertEqual(self.there(*self.one), (False, False, False))
        self.assertEqual(self.there(picked_folder, picked_branch), (False, False, False))
        self.assertEqual(self.there(loose_folder, loose_branch), (True, True, False))
        self.assertEqual(self.there(epic, EPIC), (True, True, True))
        self.assertEqual(self.kept(self.flow, EPIC), 'request')
        info = flows.load_flow(self.flow)
        self.assertEqual((info['steps']['1']['worktree_removed'], info['steps']['1']['cleaned'],
                          info['result'], 'unrecorded' in info), (True, True, 'complete', False))
        self.assertEqual(self.rows(flowclean.clean(self.flow)),
                         {loose: (False, 'unmerged'), 'epic': (False, 'request')})

        self.merged_on_host()
        out = flowclean.clean_flow(self.flow)
        self.assertEqual((out['pr'], out['state'], out['done'], out['stories']),
                         (URL, 'merged', False, []))
        self.assertEqual((out['epic']['done'], [row['id'] for row in out['side']]), (True, [loose]))
        self.assertEqual(self.there(epic, EPIC), (False, False, False))
        self.assertTrue(loose_folder.is_dir())  # not merged: it stays
        info = flows.load_flow(self.flow)
        self.assertEqual((info['epic']['worktree_removed'], info['epic']['cleaned'],
                          info['final_merge']['url']), (True, True, URL))
        self.assertEqual(self.entry(self.flow, EPIC)['cleanup']['proof']['by'], 'request')
        self.assertNotIn('keep', self.entry(self.flow, EPIC)['cleanup'])
        self.assertEqual(self.rows(flowclean.clean(self.flow)), {loose: (False, 'unmerged')})

    def test_the_report_keeps_its_commits_and_its_time_after_the_branch_is_gone(self):
        def result():
            text = termreport.render(report.report_data(self.flow), flows.load_flow(self.flow))
            return next(line for line in text.splitlines() if line.startswith('**Result:**'))
        commits = int(git(self.repo, 'rev-list', '--count', f'{self.branch}..{EPIC}'))
        self.assertGreater(commits, 1)
        created = flows.load_flow(self.flow)['created']
        self.end(done_at=created + 3 * 3600 + 12 * 60)
        line = f'**Result:** done · {EPIC} · {commits} commits · 3 h 12 min · complete'
        self.assertEqual(result(), line)
        self.merged_on_host()
        self.assertTrue(flowclean.clean_flow(self.flow)['done'])
        self.assertEqual(self.local(EPIC), '')
        self.assertEqual(result(), line)
        with flows.edit_flow(self.flow) as info:  # a flow of an older driver has no record
            del info['report_git']
        self.assertEqual(result(), line.replace(f'{commits} commits', 'commits not known'))

    def test_a_side_branch_is_proved_by_the_head_of_the_merged_request(self):
        """The epic branch is gone on the host, and a squash has no patch of one commit."""
        sid, folder, branch = self.side(self.flow)
        self.work(self.epic_wt(self.flow), {'more.txt': 'm\n'}, 'more')
        git(self.epic_wt(self.flow), 'cherry-pick', branch)
        steps.push_branch(self.flow, str(self.epic_wt(self.flow)), 'origin', EPIC)
        self.end('merged')
        self.merged_on_host()
        out = flowclean.clean_flow(self.flow)
        self.assertTrue(out['done'], out)
        proof = creation.find(flows.load_flow(self.flow), creation.repository(self.repo),
                              branch)['cleanup']['proof']
        self.assertEqual((proof['by'], proof['target']), ('patch', URL))
        self.assertEqual(len(git(self.repo, 'worktree', 'list').splitlines()), 1)

    def test_an_incomplete_flow_keeps_its_open_story_until_the_merge(self):
        two = self.story_of('2')
        flows.set_step(self.flow, '2', 'blocked', reason='no luck')
        task, folder, branch = self.side(self.flow, state='stopped', commit=False)
        self.end(result='incomplete')
        out = flowclean.clean(self.flow)
        self.assertEqual(self.rows(out), {'1': (True, None), '2': (False, 'open'),
                                          task: (False, 'open'), 'epic': (False, 'request')})
        said = {row['id']: row['kept'] for row in out['results']}
        self.assertIn('story 2 is blocked: a requeue needs its work', said['2'])
        self.assertIn(f'side task {task} is stopped: close it with side done', said[task])
        self.assertEqual(self.kept(self.flow, two[1]), 'open')
        found = self.problems()
        self.assertEqual(list(found), ['2', f'side-{task}'])
        self.assertIn(f'AP design step 2 --flow {self.flow} --state queued', found['2'])
        self.merged_on_host()
        out = flowclean.clean(self.flow)
        self.assertEqual(self.rows(out), {'2': (False, 'unmerged'), task: (False, 'open'),
                                          'epic': (True, None)})
        self.assertEqual(self.there(*two), (True, True, True))  # it holds the only copy of the work
        self.assertTrue(folder.is_dir())  # its subagent can still work there
        self.assertEqual(sorted(self.problems()), ['2', f'side-{task}'])

    def test_design_publish_after_an_incomplete_end_keeps_a_later_look_for_the_merge(self):
        two = self.story_of('2')
        flows.set_step(self.flow, '2', 'blocked', reason='no luck')
        self.set(self.flow, state='done', ends=1, result='incomplete')  # an end with no request
        out = flowcmd.publish_design(self.flow)
        self.assertEqual((out['flow_done'], out['not_done']), (False, ['2', '3']))
        record = flows.load_flow(self.flow).get('cleanup') or {}
        self.assertEqual(record.get('request'), out['pr']['url'])  # the watchdog reads the merge
        self.assertTrue(two[0].is_dir())

    def test_a_closed_request_and_a_host_that_nobody_can_read_remove_nothing(self):
        sid, folder, _ = self.side(self.flow, commit=False)
        self.end('closed')
        out = flowclean.clean(self.flow)
        self.assertEqual(self.rows(out), dict.fromkeys((sid, '1', 'epic'), (False, 'closed')))
        self.assertIn('is closed, not merged', out['results'][0]['kept'][0])
        with mock.patch.dict(os.environ, {'FAKE_GH_LOOKUP_FAILS': '1'}):
            out = flowclean.clean_flow(self.flow)
        self.assertEqual((out['state'], out['done'], out['epic']['code']), ('unread', False, 'unread'))
        self.assertTrue(folder.is_dir() and self.one[0].is_dir())
        self.request()  # the owner opened it again
        self.assertEqual(self.rows(flowclean.clean(self.flow)),
                         {sid: (True, None), '1': (True, None), 'epic': (False, 'request')})

    def test_a_request_that_is_merged_into_another_base_proves_nothing(self):
        self.end('merged')
        self.request('merged', base='dev')
        out = flowclean.clean(self.flow)
        self.assertEqual(self.rows(out), {'1': (True, None), 'epic': (False, 'unmerged')})
        self.assertIn('is merged into dev, not into', out['results'][-1]['kept'][0])
        self.assertTrue(all(self.there(self.epic_wt(self.flow), EPIC)))

    def test_an_active_epic_keeps_its_branch_after_an_early_merge(self):
        self.merged_on_host()
        with flows.edit_flow(self.flow) as info:
            info['epic']['pr'] = URL
        self.assertEqual(self.rows(flowclean.clean(self.flow)),
                         {'1': (False, 'unmerged'), 'epic': (False, 'request')})
        self.assertNotIn('final_merge', flows.load_flow(self.flow))
        self.assertTrue(self.epic_wt(self.flow).is_dir())

    def test_a_flow_with_no_creation_record_names_its_work(self):
        self.end()
        for branch in (EPIC, self.one[1]):
            self.forget(self.flow, branch)
        out = flowclean.clean(self.flow)
        self.assertEqual(self.rows(out), {'1': (False, 'no-record'), 'epic': (False, 'request')})
        epic = flows.load_flow(self.flow)['epic']['worktree']
        self.assertEqual(flows.load_flow(self.flow)['unrecorded'], [
            {'kind': 'story', 'id': '1', 'branch': self.one[1], 'folder': str(self.one[0]),
             'code': 'no-record', 'left': list(removal.PARTS), 'remote': 'origin'},
            {'kind': 'epic', 'id': 'epic', 'branch': EPIC, 'folder': epic, 'code': 'request'}])
        # the owner removes the story by hand, with the commands of the report
        for command in re.findall(r'git -C .+?(?=\. |, |$)', self.problems()['1']):
            subprocess.run(shlex.split(command), check=True, capture_output=True)
        self.assertEqual(self.there(*self.one), (False, False, False))
        flowclean.clean(self.flow)
        self.assertEqual(self.problems(), {})
        info = flows.load_flow(self.flow)
        self.assertEqual([row['id'] for row in info['unrecorded']], ['epic'])
        self.assertTrue(info['steps']['1']['cleaned'])


class Report(EpicCase):
    """The report of the flow after the clean-up."""

    def rows(self):
        return {row['subject']: (row['state'], row['merged'], row['reason'])
                for row in report.report_data(self.flow)['cleanup']}

    def conflict(self, sha):
        """The last conflict of the epic was with the commit sha of the base."""
        story = conductrec.story(None, 'epic')
        conductrec.update_story(self.flow, 'epic', progress=conductrec.stage_progress(
            story, conflict={'story': 'a', 'epic': sha}))

    def test_a_final_worktree_that_stays_after_the_merge_needs_the_owner(self):
        self.on_host(('commit', '-q', '--allow-empty', '-m', 'not in the epic'))
        git(self.repo, 'fetch', '-q', 'origin')
        self.conflict(git(self.repo, 'rev-parse', f'origin/{self.branch}'))
        self.end()
        flowclean.clean(self.flow)
        self.assertEqual((self.problems(), self.rows()['epic'][:2]), ({}, ('kept', False)))
        self.merged_on_host()
        real = removal.git

        def fails(repo, *args, **kwargs):
            return (1, 'busy') if args[:2] == ('worktree', 'remove') else real(repo, *args, **kwargs)
        with mock.patch.object(removal, 'git', fails):
            flowclean.clean(self.flow)
        self.assertEqual(self.rows()['epic'],
                         ('kept', True, 'Git or the system refused the removal'))
        self.assertIn(f'run AP flow cleanup --flow {self.flow}', self.problems()['epic'])
        flowclean.clean_flow(self.flow)
        self.assertEqual((self.problems(), set(self.rows().values())), ({}, {('removed', True, None)}))
        self.assertFalse(self.local(EPIC))
        self.assertEqual(report.report_data(self.flow)['conflicts'],
                         [{'story': 'epic', 'resolved': False}])

    def test_the_views_of_a_flow_work_after_its_last_clean_up(self):
        self.conflict(git(self.repo, 'rev-parse', self.branch))
        self.end('merged')
        self.merged_on_host()
        flowclean.clean(self.flow)
        self.assertEqual(self.there(self.epic_wt(self.flow), EPIC), (False, False, False))
        self.assertEqual(self.ap('flow', 'status', '--flow', self.flow)['state'], 'done')
        out = self.ap('flow', 'next', '--flow', self.flow, '--timeout', '0', '--json')
        self.assertEqual((out['state'], 'done' in flowtext.flow_text(out)), ('done', True))
        data = self.ap('report', '--flow', self.flow)
        self.assertEqual((data['result'], data['pull_request']['url'], data['problems']),
                         ('complete', URL, []))
        self.assertEqual(data['conflicts'], [{'story': 'epic', 'resolved': True}])  # its branch is gone
        self.assertNotIn('commits', data['git'])


class Races(EpicCase):
    """The state of the flow changes during the clean-up, or a kill comes."""

    def files(self):
        return sorted(str(path) for path in self.base_dir.iterdir()), git(self.repo, 'branch')

    def test_a_held_flow_and_a_flow_that_opens_again_lose_nothing(self):
        self.end()
        before = self.files()
        for state in flows.HELD_STATES:
            with self.subTest(state=state):
                self.set(self.flow, state=state)
                self.assertEqual(flowclean.clean(self.flow)['refused'][0], 'held')
                with self.assertRaisesRegex(flows.FlowError, f'is {state}: it keeps its files'):
                    flowclean.clean_flow(self.flow)
        self.set(self.flow, state='done', reopening=['2'])
        self.assertEqual(flowclean.clean(self.flow)['refused'][0], 'changed')
        self.set(self.flow, reopening=[], taken_over='flow-new')
        with self.assertRaisesRegex(flows.FlowError, 'flow-new took over'):
            flowclean.clean_flow(self.flow)
        self.assertEqual(self.files(), before)

    def test_a_flow_that_changes_after_the_reads_loses_nothing(self):
        self.end()
        before, real = self.files(), flowclean.read_job
        for change in ({'state': 'active'}, {'state': 'done', 'ends': 2}, {'state': 'stopped'},
                       {'state': 'done', 'reopening': ['2']}):
            with self.subTest(change=change):
                self.end()
                with flows.edit_flow(self.flow) as info:
                    info.pop('reopening', None)

                def late(*args):
                    job = real(*args)
                    self.set(self.flow, **change)
                    return job
                with mock.patch.object(flowclean, 'read_job', late):
                    out = flowclean.clean(self.flow)
                self.assertIn(out['refused'][0], ('changed', 'held'))
                self.assertEqual((out['results'], self.files()), ([], before))
                self.assertIsNone(self.kept(self.flow, EPIC))  # no reason of the old state

    def test_a_requeue_during_a_removal_waits_and_keeps_its_story(self):
        two = self.story_of('2')
        flows.set_step(self.flow, '2', 'blocked', reason='no luck')
        self.end(result='incomplete')
        out, said = self.during(('worktree', 'remove'),
                                lambda: flowreopen.reopen(self.flow, '2'))
        self.assertEqual((self.rows(out)['1'], said), ((True, None), []))
        info = flows.load_flow(self.flow)
        self.assertEqual((info['state'], info['steps']['2']['state']), ('active', 'queued'))
        self.assertEqual(self.there(*two), (True, True, True))
        self.assertTrue(info['steps']['1']['cleaned'])

    def test_a_requeue_that_waits_for_the_last_removal_is_refused(self):
        """Its look at the host came before the merge, so only the saved merge can stop it."""
        self.story_of('2')
        flows.set_step(self.flow, '2', 'blocked', reason='no luck')
        flowclean.clean(self.flow)
        self.end('merged', result='incomplete')
        self.merged_on_host()
        out, said = self.during(('worktree', 'remove'),
                                lambda: flowreopen.reopen(self.flow, '2'))
        self.assertEqual(self.rows(out)['epic'], (True, None))
        self.assertEqual(said, [f'the final pull request {URL} {flowreopen.MERGED}'])
        self.assertEqual(flows.load_flow(self.flow)['state'], 'done')

    def test_a_new_question_during_a_removal_waits_and_stops_the_rest(self):
        sid, folder, _ = self.side(self.flow, commit=False)
        self.end()

        def ask():
            with common.file_lock(common.flow_dir(self.flow) / 'flow.lock'):
                flowdone.reopen(self.flow)
        real = flowclean.attempt

        def after_the_question(flow, start, final, work, job):
            if work.kind != 'side':  # the side task goes first
                for _ in range(300):
                    if flows.load_flow(flow)['state'] == 'active':
                        break
                    time.sleep(0.1)
            return real(flow, start, final, work, job)
        with mock.patch.object(flowclean, 'attempt', after_the_question):
            out, said = self.during(('worktree', 'remove'), ask)
        self.assertEqual((said, folder.is_dir()), ([], False))
        self.assertEqual(flows.load_flow(self.flow)['state'], 'active')
        self.assertEqual((out['refused'][0], self.one[0].is_dir()), (flowclean.CHANGED, True))

    def test_a_kill_is_finished_by_the_next_clean_up(self):
        self.end()
        with self.killed('cleanup.removed'):
            flowclean.clean(self.flow)
        self.assertEqual(self.there(*self.one), (False, True, True))
        self.assertNotIn('worktree_removed', flows.load_flow(self.flow)['steps']['1'])
        with mock.patch.object(flowclean, 'save', side_effect=Killed), self.assertRaises(Killed):
            flowclean.clean(self.flow)
        self.assertEqual(self.there(*self.one), (False, False, False))
        self.assertNotIn('cleaned', flows.load_flow(self.flow)['steps']['1'])
        self.assertEqual(self.rows(flowclean.clean(self.flow)), {'epic': (False, 'request')})
        self.assertTrue(flows.load_flow(self.flow)['steps']['1']['cleaned'])
        self.assertFalse((self.state / 'places.lock').exists())

    def test_a_busy_lock_removes_nothing_and_is_no_error(self):
        self.end()
        with common.file_lock(self.state / 'places.lock'), \
                mock.patch.object(common, 'LOCK_WAIT_S', 0.1):
            out = flowclean.clean(self.flow)
        self.assertEqual(self.rows(out), {'1': (False, 'busy'), 'epic': (False, 'request')})
        self.assertTrue(self.one[0].is_dir())


class Driver(EpicCase):
    """`tidy`: the clean-up that the driver starts itself."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        del os.environ['AUTOPILOT_END_STAGES']  # the end stages of the conductor are on
        with flows.edit_flow(self.flow) as info:  # the epic has one story
            del info['steps']['2'], info['steps']['3']

    def log(self):
        return [entry for entry in common.read_jsonl(common.flow_dir(self.flow) / 'decisions.jsonl')
                if entry.get('cleanup') == 'flow']

    def at_create(self, *folders):
        """Which of the folders are there when the final request opens? A list, after the create."""
        seen, real = [], prhost.create_pr

        def create(*args, **kwargs):
            seen.extend(folder.is_dir() for folder in folders)
            return real(*args, **kwargs)
        patcher = mock.patch.object(prhost, 'create_pr', create)
        patcher.start()
        self.addCleanup(patcher.stop)
        return seen

    def test_a_stop_answer_and_a_held_flow_start_no_clean_up(self):
        for state in flows.HELD_STATES:
            self.set(self.flow, state=state, report_git=None)
            flowclean.tidy(self.flow)
            self.assertEqual(flows.load_flow(self.flow)['report_git']['branch'], EPIC)  # the report
        self.set(self.flow, state='active')
        qid = conductprompt.driver_question(self.flow, 'Stop the flow, or try again?',
                                            ['Stop the flow', 'Try again'], 'why', why='start')
        questions.answer(qid, choice=1)
        flowclean.tidy(self.flow)
        self.assertEqual(self.there(*self.one), (True, True, True))
        self.assertNotIn('cleanup', self.entry(self.flow, EPIC))
        self.set(self.flow, superseded=[qid])  # `flow resume` made the answer obsolete
        flowclean.tidy(self.flow)
        self.assertEqual(self.there(*self.one), (False, False, False))

    def test_a_clean_up_that_fails_is_one_line_of_the_flow_log(self):
        for error in (OSError('the disk is full'), SystemExit(1)):
            for _ in (1, 2):
                with mock.patch.object(flowclean, 'read_final', side_effect=error):
                    flowclean.tidy(self.flow)
        self.assertEqual([entry['reason'] for entry in self.log()], ['OSError: the disk is full'])
        for flow in (None, 'flow-unknown'):  # a run outside a flow
            flowclean.tidy(flow)

    def test_the_driver_leaves_a_folder_that_goes_and_a_person_keeps_it(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.one[0])
        flowclean.tidy(self.flow)
        self.assertTrue(self.one[0].is_dir())
        self.assertEqual(self.entry(self.flow, self.one[1])['cleanup']['worktree'], removal.INSIDE)
        flowclean.tidy(self.flow, leave=True)
        self.assertEqual(self.there(*self.one), (False, False, False))
        self.assertTrue(os.path.samefile(os.getcwd(), self.repo))

    def test_the_last_end_pass_makes_no_call_of_the_host(self):
        alone = self.base_dir / 'alone'  # a repository with no remote needs no host
        alone.mkdir()
        git(alone, 'init', '-q', '-b', 'main')
        save(alone, 'x\n')
        out = side.start(self.flow, 'write it', 'claude', worktree=True, repo=str(alone))
        folder = Path(out['work']['path'])
        with side.edit(self.flow) as tasks:
            tasks[out['id']]['state'] = 'done'
        before, called = self.gh(), self.base_dir / 'called'
        with mock.patch.dict(os.environ, {'GIT_SSH_COMMAND': f"touch '{called.as_posix()}'; false"}):
            endpass.clean_up(self.flow, str(self.repo))
            self.assertFalse(folder.is_dir())
            self.assertEqual(self.there(*self.one), (True, True, True))
            self.assertEqual((self.kept(self.flow, self.one[1]), self.kept(self.flow, EPIC)),
                             (flowclean.NO_HOST, 'request'))
            self.end()  # the state of the request needs the host: nothing goes
            endpass.clean_up(self.flow, str(self.repo))
            self.assertEqual(self.kept(self.flow, EPIC), flowclean.NO_HOST)
        self.assertEqual((self.gh(), called.exists()), (before, False))
        flowclean.clean(self.flow)  # the next clean-up reads the host
        self.assertEqual(self.there(*self.one), (False, False, False))
        self.assertEqual(self.kept(self.flow, EPIC), 'request')

    def test_flow_done_cleans_up_after_the_end(self):
        qid = conductprompt.driver_question(self.flow, 'Go on?', ['Try again', 'Stop the flow'], 'why',
                                            why='start')
        with self.assertRaisesRegex(flows.FlowError, 'a question waits'):
            flowcmd.finish_flow(self.flow)
        self.assertTrue(self.one[0].is_dir())  # no end, no clean-up
        questions.answer(qid, choice=1)
        self.assertEqual(flowcmd.finish_flow(self.flow)['state'], 'done')
        self.assertEqual(self.there(*self.one), (False, False, False))
        self.assertEqual(self.there(self.epic_wt(self.flow), EPIC), (True, True, True))

    def test_design_publish_by_hand_cleans_up_before_the_request_and_after_the_end(self):
        seen = self.at_create(self.one[0], self.epic_wt(self.flow))
        with mock.patch.object(flowcmd, 'tidy', wraps=flowclean.tidy) as tidy:
            out = flowcmd.publish_design(self.flow)
        self.assertEqual((seen, out['flow_done'], out['pr']['draft'], tidy.call_count),
                         ([False, True], True, False, 2))
        self.assertEqual(self.there(*self.one), (False, False, False))
        self.assertEqual(flows.load_flow(self.flow)['result'], 'complete')

    def test_a_kept_worktree_is_a_problem_of_the_report_and_not_of_the_request(self):
        note = self.one[0] / 'note.txt'
        note.write_text('not committed\n', encoding='utf-8')
        task, _, branch = self.side(self.flow, commit=False)
        out = flowcmd.publish_design(self.flow)
        data = report.report_data(self.flow)
        self.assertEqual((out['pr']['draft'], data['pull_request']['draft'], data['result']),
                         (False, False, 'complete'))
        self.assertEqual({row['subject']: (row['branch'], row['state'], row['merged'])
                          for row in data['cleanup']}, {
            'epic': (EPIC, 'kept', False), '1': (self.one[1], 'kept', True),
            f'side-{task}': (branch, 'removed', True)})
        self.assertNotIn('write it', repr(data))  # the brief
        self.assertIn(f'git -C {shlex.quote(str(self.one[0]))} status', self.problems()['1'])
        self.assertEqual(list(self.problems()), ['1'])
        note.unlink()
        flowclean.clean_flow(self.flow)
        self.assertEqual(self.problems(), {})  # the removal ends the row

    def test_the_conductor_cleans_up_before_it_opens_the_request(self):
        self.addCleanup(os.chdir, os.getcwd())
        seen = self.at_create(self.one[0])
        self.assertIsNone(conductepic.open_request(self.flow, flows.load_flow(self.flow)))
        self.assertEqual(seen, [False])

    def test_design_publish_again_after_the_merge_keeps_the_epic_worktree(self):
        first = flowcmd.publish_design(self.flow)
        self.assertTrue(first['flow_done'])
        self.on_host(('merge', '-q', '--no-ff', '--no-edit', f'origin/{EPIC}'))
        path = Path(os.environ['FAKE_PR_STATE'])
        found = json.loads(path.read_text(encoding='utf-8'))
        found[-1]['state'] = 'merged'
        path.write_text(json.dumps(found), encoding='utf-8')
        again = flowcmd.publish_design(self.flow)
        self.assertEqual(again['pr']['url'], first['pr']['url'])
        self.assertEqual(self.there(self.epic_wt(self.flow), EPIC), (False, False, False))

    def test_the_request_from_the_pushed_commits_comes_after_the_clean_up(self):
        epic = self.epic_wt(self.flow)
        (epic / 'notes.txt').write_text('not committed\n', encoding='utf-8')
        seen = self.at_create(self.one[0])
        out, problem = epicdirty.pushed_request(self.flow, flows.load_flow(self.flow))
        self.assertEqual((problem, seen, out['pr']['created']), (None, [False], True))
        self.assertTrue((epic / 'notes.txt').is_file())

    def test_the_end_of_the_flow_cleans_up_after_the_last_write_of_the_request(self):
        for written in (False, True):
            with mock.patch.object(finalpr, 'apply', return_value=written):
                self.request()
                with flows.edit_flow(self.flow) as info:
                    info['epic']['pr'] = URL
                self.assertEqual(flowend.settle(self.flow), written)
            self.assertEqual(self.one[0].is_dir(), not written)
        with mock.patch.object(flowclean, 'clean', side_effect=OSError('no space')):
            self.assertTrue(flowend.settle(self.flow))  # it holds no end

    def test_the_end_of_the_design_stage_removes_the_side_work(self):
        flow = flows.start_flow('complex', 'build it', str(self.repo))['flow']
        _, folder, branch = self.side(flow, commit=False)
        given = {'subject': conductrec.DESIGN, 'reason': 'no reply', 'cause': 'q1', 'action': None}
        conductrec.update(flow, given_up=given)
        self.assertEqual(flowend.end(mock.Mock(flow=flow, result=str), given), 'done')
        self.assertEqual(self.there(folder, branch), (False, False, False))
        info = flows.load_flow(flow)
        self.assertEqual((info['state'], info['result']), ('done', 'incomplete'))


class Simple(CleanCase):
    """A simple flow whose run branch the driver made, with a commit and a push."""

    def setUp(self):
        super().setUp()
        self.flow = self.simple()
        self.wt = self.run_of(RUN_BRANCH, 'run-wt')

    def run_of(self, branch, folder):
        """A run in a new worktree: the current run of the flow."""
        wt = Path(self.move(self.flow, folder, branch)['target'])
        self.set(self.flow, run={'path': str(wt), 'branch': branch, 'base': self.branch})
        self.work(wt, {f'{folder}.txt': f'{folder}\n'}, folder)
        steps.push_branch(self.flow, str(wt), 'origin', branch)
        return wt

    def publish_run(self, branch, state='open'):
        self.request(state, branch)
        self.set(self.flow, state='done', ends=1, publish={
            'pr': URL, 'branch': branch, 'base': self.branch, 'remote': 'origin', 'done': True})

    def test_an_older_run_goes_when_the_current_run_has_its_work(self):
        new = self.run_of('feature/second', 'second-wt')
        self.publish_run('feature/second')
        self.assertEqual(self.rows(flowclean.clean(self.flow))['simple'], (False, 'request'))
        self.assertEqual(self.there(self.wt, RUN_BRANCH), (True, True, True))  # not merged
        git(new, 'merge', '-q', '--no-edit', RUN_BRANCH)
        steps.push_branch(self.flow, str(new), 'origin', 'feature/second')
        out = flowclean.clean_flow(self.flow)
        self.assertEqual((out['state'], out['removed'], out['done'], out['branch']),
                         ('open', False, False, 'feature/second'))
        self.assertEqual([(row['branch'], row['done']) for row in out['runs']], [(RUN_BRANCH, True)])
        self.assertEqual(self.there(self.wt, RUN_BRANCH), (False, False, False))
        self.on_host(('merge', '-q', '--no-ff', '--no-edit', 'origin/feature/second'))
        self.publish_run('feature/second', 'merged')
        out = flowclean.clean_flow(self.flow)
        self.assertEqual((out['state'], out['removed'], out['done'], out['kept'], out['pr']),
                         ('merged', True, True, [], URL))
        self.assertTrue(flows.load_flow(self.flow)['run']['cleaned'])
        again = flowclean.clean_flow(self.flow)
        self.assertEqual((again['already'], again['done'], again['kept']), (True, True, []))

    def test_the_branch_of_the_final_request_is_no_older_run(self):
        self.publish_run(RUN_BRANCH)
        new = self.run_of('feature/second', 'second-wt')
        git(new, 'merge', '-q', '--no-edit', RUN_BRANCH)
        steps.push_branch(self.flow, str(new), 'origin', 'feature/second')
        flowclean.clean(self.flow)
        self.assertEqual(self.there(self.wt, RUN_BRANCH), (True, True, True))
        self.assertEqual(self.kept(self.flow, RUN_BRANCH), 'request')

    def test_the_branch_of_a_create_that_a_kill_left_is_no_older_run(self):
        self.set(self.flow, final_create={'branch': RUN_BRANCH, 'base': self.branch})
        new = self.run_of('feature/second', 'second-wt')
        git(new, 'merge', '-q', '--no-edit', RUN_BRANCH)
        steps.push_branch(self.flow, str(new), 'origin', 'feature/second')
        flowclean.clean(self.flow)
        self.assertEqual(self.there(self.wt, RUN_BRANCH), (True, True, True))
        self.assertEqual(self.kept(self.flow, RUN_BRANCH), 'request')

    def test_a_newer_run_of_an_active_flow_keeps_its_worktree_after_the_merge(self):
        published = self.session(self.flow, None, self.wt)
        self.request('merged', RUN_BRANCH)
        self.on_host(('merge', '-q', '--no-ff', '--no-edit', f'origin/{RUN_BRANCH}'))
        self.set(self.flow, publish={'pr': URL, 'branch': RUN_BRANCH, 'base': self.branch,
                                     'remote': 'origin', 'session': published})
        newer = self.session(self.flow, None, self.wt, status='failed')
        flowclean.clean(self.flow)
        self.assertEqual(self.there(self.wt, RUN_BRANCH), (True, True, True))
        shutil.rmtree(self.state / 'sessions' / newer)
        flowclean.clean(self.flow)
        self.assertEqual(self.there(self.wt, RUN_BRANCH), (False, False, False))

    def test_a_publish_again_after_the_merge_keeps_the_branch_that_it_publishes(self):
        session = self.session(self.flow, None, self.wt)
        self.publish_run(RUN_BRANCH, 'merged')
        self.on_host(('merge', '-q', '--no-ff', '--no-edit', f'origin/{RUN_BRANCH}'))
        with contextlib.redirect_stdout(io.StringIO()) as said:
            cli.cmd_publish_flow(cli.build_parser().parse_args(['publish', session]))
        out = json.loads(said.getvalue())
        self.assertTrue(out['pushed'], out)  # not `the run made no branch`

    def test_the_end_of_a_flow_with_no_request_removes_the_side_work(self):
        _, folder, branch = self.side(self.flow, commit=False)
        with mock.patch.dict(os.environ):
            del os.environ['AUTOPILOT_END_STAGES']
            self.assertTrue(flowend.settle(self.flow))
        self.assertEqual(self.there(folder, branch), (False, False, False))

    def test_the_choice_push_or_off_leaves_the_run_as_the_deliverable(self):
        self.on_host(('merge', '-q', '--no-ff', '--no-edit', f'origin/{RUN_BRANCH}'))  # also merged
        sid, folder, _ = self.side(self.flow, commit=False)
        self.set(self.flow, state='done', ends=1, publish_choice={'mode': 'pr', 'draft': False},
                 no_request={'branch': RUN_BRANCH, 'mode': 'push', 'reason': 'x', 'step': None})
        for mode in ('push', 'off'):
            with self.subTest(mode=mode):
                out = flowclean.clean_flow(self.flow)
                self.assertEqual((out['code'], out['done'], out['removed'], out['branch']),
                                 ('deliverable', True, False, RUN_BRANCH))
                self.assertIn(f'the publish choice {mode}', out['kept'][0])
                self.assertEqual(self.there(self.wt, RUN_BRANCH), (True, True, True))
                self.assertEqual(self.entry(self.flow, RUN_BRANCH)['cleanup'],
                                 {'keep': 'deliverable'})
                self.assertFalse(folder.is_dir())
                rows = {row['subject']: row['state'] for row in report.report_data(self.flow)['cleanup']}
                self.assertEqual((rows, list(self.problems())),
                                 ({'simple': 'deliverable', f'side-{sid}': 'removed'}, ['simple']))
                with flows.edit_flow(self.flow) as info:  # with no publish, the choice counts
                    info.pop('no_request', None)
                    info['publish_choice']['mode'] = 'off'
        self.publish_run(RUN_BRANCH)  # the owner wants a request after all
        flowclean.clean(self.flow)
        self.assertEqual(self.kept(self.flow, RUN_BRANCH), 'request')

    def test_the_publish_by_hand_cleans_up_before_the_request_and_after_the_end(self):
        """The older run has its proof only after the push of the current run."""
        new = Path(self.move(self.flow, 'second-wt', 'feature/second')['target'])
        self.set(self.flow, run={'path': str(new), 'branch': 'feature/second', 'base': self.branch})
        git(new, 'merge', '-q', '--no-edit', RUN_BRANCH)
        self.work(new, {'second.txt': 'x\n'}, 'second')
        _, folder, _ = self.side(self.flow, commit=False)
        session, seen, real = self.session(self.flow, None, new), [], prhost.create_pr

        def create(*args, **kwargs):
            seen.extend((folder.is_dir(), self.wt.is_dir()))
            return real(*args, **kwargs)
        with mock.patch.object(prhost, 'create_pr', create), \
                contextlib.redirect_stdout(io.StringIO()) as said:
            cli.cmd_publish_flow(cli.build_parser().parse_args(['publish', session]))
        self.assertTrue(json.loads(said.getvalue())['flow_done'], said.getvalue())
        self.assertEqual(seen, [False, True])
        self.assertEqual(self.there(self.wt, RUN_BRANCH), (False, False, False))
        self.assertEqual(self.there(new, 'feature/second'), (True, True, True))
        self.assertEqual(self.kept(self.flow, 'feature/second'), 'request')

    def test_a_run_in_the_main_checkout_is_named(self):
        self.set(self.flow, run=None)
        git(self.repo, 'branch', 'feature/in-place')
        self.request('merged', 'feature/in-place')
        self.set(self.flow, state='done', publish={
            'pr': URL, 'branch': 'feature/in-place', 'base': self.branch, 'remote': 'origin'})
        out = flowclean.clean_flow(self.flow)
        self.assertIn('has no run worktree', out['run_error'])
        self.assertIn(('feature/in-place', 'no-record'),
                      [(row['branch'], row['code']) for row in out['runs']])
        self.assertEqual([(row['branch'], row['code']) for row
                          in flows.load_flow(self.flow)['unrecorded']],
                         [('feature/in-place', 'no-record')])
        self.assertTrue(self.local('feature/in-place'))

    def test_a_closed_request_and_an_unreadable_host_keep_the_run(self):
        self.publish_run(RUN_BRANCH, 'closed')
        out = flowclean.clean_flow(self.flow)
        self.assertEqual((out['state'], out['removed'], out['done'], out['pr']),
                         ('closed', False, False, URL))
        self.assertIn('is closed, not merged', out['kept'][0])
        with mock.patch.dict(os.environ, {'FAKE_GH_LOOKUP_FAILS': '1'}), \
                self.assertRaisesRegex(flows.FlowError, '502'):
            flowclean.clean_flow(self.flow)
        self.assertEqual(self.there(self.wt, RUN_BRANCH), (True, True, True))


if __name__ == '__main__':
    unittest.main()

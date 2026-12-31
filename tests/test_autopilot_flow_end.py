"""flowend: each end of a flow with a merged story has its final request (Story 8 of the retry epic).

The classes make the passes of the conductor in this process over `PushedCase` of
test_autopilot_conductor_epic: a real epic worktree with a bare remote, the real `design publish`, a
fake `gh` that keeps its requests, and fake decision models. No real pull request opens. The fake
`gh` fails the test on a merge of a request and on a commit status.

Each test makes real Git repositories, so this file is in INTEGRATION of scripts/run_tests.py.
"""
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductepic, conductgiveup, conductlaunch, conductprompt, epicdirty, finalpr, flowcmd,
    flowdone, flowend, flows, prhost, publishretry, questions, retry, steps)
import autopilot_epicgit  # noqa: E402
import test_autopilot_conductor_epic as epic_tests  # noqa: E402  (no test runs twice)
from test_autopilot_conductor_end import Killed, STOP_FLOW, run_check  # noqa: E402

NO_DRAFTS = 'GraphQL: Draft pull requests are not supported in this repository.'
SERVER = 'HTTP 502: Bad Gateway'


class EndCase(epic_tests.PushedCase):
    """Two stories are merged. Story 3 is blocked, with its problem."""

    def setUp(self):
        super().setUp()
        self.real_publish()
        with flows.edit_flow(self.flow) as info:
            info['steps']['3'].update(state='queued')
            del info['steps']['3']['merged_sha'], info['steps']['3']['merged_at']
        flows.set_step(self.flow, '3', 'blocked', reason='the run failed')

    def info(self):
        return flows.load_flow(self.flow)

    def ended(self, limit=8):
        """Passes until the flow ends; its result."""
        self.assertEqual(self.settle(limit), {'flow': self.flow, 'conductor': 'done'})
        info = self.info()
        self.assertEqual((info['state'], self.record()['state']), ('done', 'done'))
        return info['result']

    def open_problems(self):
        """(class, subject) of each open problem."""
        return sorted((note['class'], note['subject']) for note in retry.problems(self.flow).values()
                      if note['state'] == retry.OPEN)

    def request(self):
        """The one request on the host."""
        [row] = self.requests.rows
        return row

    def no_reply(self):
        """The open question of the epic step ends with no answer; its `why`."""
        [q] = self.open_questions()
        self.assertEqual(q['qid'], self.record()['epic']['ask']['qid'])
        questions.cancel(self.flow, 'no reply', qid=q['qid'])
        return self.record()['epic']['ask']['why']

    def merge_story_3(self):
        """Story 3 ran again, and its merge is on the pushed epic branch."""
        sha = self.git.work({'story3.txt': 'x\n'}, 'merge of story 3')
        with flows.edit_flow(self.flow) as info:
            info['steps']['3'].update(state='done', merged_sha=sha, merged_at=1)

    def requeue(self):
        with mock.patch.object(conductlaunch, 'start', return_value={'method': 'popen'}):
            flowcmd.requeue(self.flow, '3')
        self.restart()


class Missing(EndCase):
    """A story of the epic is not merged."""

    def test_one_blocked_story_gives_a_draft_that_lists_it(self):
        self.head_checks(run_check('SUCCESS'))
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        row = self.request()
        self.assertEqual((self.requests.creates, row['draft'], row['base'], row['state']),
                         ([True], True, self.branch, 'open'))
        self.assertTrue(row['body'].startswith(f'{finalpr.START}\n**{finalpr.WARNING}.**'))
        self.assertIn('- **story 3**: `', row['body'])
        self.assertIn('the run failed', row['body'])
        self.assertNotIn('- **story 1**', row['body'])
        info = self.info()
        self.assertEqual((info['epic']['pr'], info[finalpr.FIELD]['state'], self.open_questions()),
                         (row['url'], finalpr.DRAFT, []))
        self.assertEqual(self.notes(conductepic.READY), [])  # it is not ready to merge

    def test_no_merged_story_opens_no_request(self):
        with flows.edit_flow(self.flow) as info:
            for sid in ('1', '2'):
                info['steps'][sid].update(state='failed')
        before = self.repo_state()
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        self.assertEqual((self.requests.creates, self.repo_state(), self.info()['epic']['pr']),
                         ([], before, None))
        self.assertEqual(len(self.notes(conductepic.NO_EPIC_PR)), 1)

    def test_a_requeue_that_solves_the_last_problem_makes_the_draft_ready(self):
        self.head_checks(run_check('SUCCESS'))
        self.ended()
        self.requeue()
        self.assertEqual(self.info()['state'], 'active')
        self.assertTrue(self.request()['draft'])  # the problem is open until the story is merged
        self.merge_story_3()
        self.head_checks(run_check('SUCCESS'))
        self.assertIsNone(self.step())
        self.head_checks(run_check('SUCCESS'))  # the publish moved the design: a new head
        self.assertEqual(self.ended(), flowdone.COMPLETE)
        row = self.request()
        self.assertEqual((self.requests.creates, row['draft'], self.open_problems()),
                         ([True], False, []))
        self.assertNotIn(finalpr.START, row['body'])
        self.assertIn('Pushed goal.', row['body'])
        self.assertNotIn(finalpr.FIELD, self.info())

    def test_a_draft_that_a_person_marked_ready_stays_as_it_is(self):
        self.head_checks(run_check('SUCCESS'))
        self.ended()
        row = self.request()
        row.update(draft=False, body='the words of a person')
        self.requeue()
        flows.set_step(self.flow, '3', 'blocked', reason='it failed again')
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        self.assertEqual((row['draft'], row['body'], self.requests.creates),
                         (False, 'the words of a person', [True]))
        self.assertEqual(self.info()[finalpr.FIELD]['state'], finalpr.READY)

    def test_a_host_with_no_drafts_gets_a_normal_request_with_the_list(self):
        self.requests.no_drafts = NO_DRAFTS
        self.head_checks(run_check('SUCCESS'))
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        row = self.request()
        self.assertEqual((self.requests.creates, row['draft'], self.info()[finalpr.FIELD]['state']),
                         ([True, False], False, finalpr.NO_DRAFTS))
        self.assertIn('- **story 3**: `', row['body'])
        self.assertEqual(self.open_problems(), [('story', '3')])

    def test_a_requeue_before_the_close_keeps_the_flow_open(self):
        self.head_checks(run_check('SUCCESS'))
        real = flowend.settle

        def settle(*args, **kwargs):
            out = real(*args, **kwargs)
            self.requeue()
            return out
        with mock.patch.object(flowend, 'settle', settle):
            self.assertFalse(flowend.close(self.flow, 'the work ended'))
        self.assertEqual((self.info()['state'], self.info()['steps']['3']['state']),
                         ('active', 'queued'))

    def test_a_kill_at_each_step_of_the_end_does_nothing_twice(self):
        self.head_checks(run_check('SUCCESS'))
        for point in ('design-publish.opened', 'finalpr.text', 'finalpr.draft'):
            def kill(name, point=point):
                if name == point:
                    raise Killed(name)
            with mock.patch.object(common, 'crash_point', kill), self.assertRaises(Killed):
                self.settle()
            self.assertEqual(self.info()['state'], 'active')
            self.restart()
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        row = self.request()
        self.assertEqual((self.requests.creates, row['draft'], row['body'].count(finalpr.START),
                          self.open_problems()), ([True], True, 1, [('story', '3')]))


class Checked(epic_tests.PushedCase):
    """Each story is merged, and the final request has a result."""

    info, ended, open_problems, request, no_reply = (
        EndCase.info, EndCase.ended, EndCase.open_problems, EndCase.request, EndCase.no_reply)

    def setUp(self):
        super().setUp()
        self.real_publish()
        autopilot_fence.limits(self, decision_retry_delay='0s', fix_retries=0,
                               worktree_retries=1, worktree_retry_delay='0s',
                               publish_retry_delay='0s')

    def published(self):
        self.assertIsNone(self.step())
        self.assertFalse(self.request()['draft'])

    def test_a_missing_approval_keeps_a_normal_request(self):
        self.published()
        self.head_checks(run_check('SUCCESS'), mergeStateStatus='BLOCKED',
                         reviewDecision='REVIEW_REQUIRED')
        self.assertEqual(self.ended(), flowdone.COMPLETE)
        row = self.request()
        self.assertEqual((self.requests.creates, row['draft'], row['state']), ([False], False, 'open'))
        self.assertNotIn(finalpr.START, row['body'])
        self.assertEqual(self.open_problems(), [])

    def test_failed_final_checks_with_no_attempt_left_give_a_draft(self):
        self.published()
        self.head_checks(run_check('FAILURE'))
        self.go(2)
        self.model_ends(self.ref(epic_tests.CI), {'outcome': 'fixed', 'summary': 'it says so'})
        self.go(3)
        self.assertEqual(self.no_reply(), epic_tests.CI)
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        row = self.request()
        self.assertEqual((self.requests.creates, row['draft'], row['state']), ([False], True, 'open'))
        self.assertIn('- **the epic**: `no fix attempt is left for the event ci-failed`', row['body'])
        # the published request has the last state: the end opens nothing from the pushed commits
        self.assertEqual((self.notes(epicdirty.OPENED), flowdone.epic_published(self.info())),
                         ([], True))

    def test_a_conflict_with_no_attempt_left_opens_the_request_from_the_pushed_commits(self):
        self.git.move_base({'README.md': 'base text\n'})
        self.git.work({'README.md': 'epic text\n'})
        self.assertIsNone(self.step())
        self.model_ends(self.ref(epic_tests.MERGE), {'outcome': 'fixed', 'summary': 'it says so'})
        self.go(2)
        self.assertEqual((self.git.merge_open(), self.requests.creates), (True, []))
        before = self.repo_state()
        self.assertEqual(self.no_reply(), epic_tests.MERGE)
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        row = self.request()
        self.assertEqual((self.requests.creates, row['draft'], self.repo_state()),
                         ([True], True, before))  # no commit, no push and no base merge
        self.assertTrue(self.git.merge_open())
        self.assertIn(f'opened from the pushed commit `{before[1]}`', row['body'])
        self.assertIn('- **the epic**: `no fix attempt is left for the event merge-conflict`',
                      row['body'])
        self.assertEqual([note['reason'] for note in self.notes(epicdirty.OPENED)], [row['url']])

    def test_a_dirty_worktree_opens_the_request_from_the_pushed_commits(self):
        path = self.dirty()
        before = self.repo_state()
        with mock.patch.object(epicdirty, 'left_out',
                               return_value=['design move that did not land: a to b']):
            self.go(2)
        self.assertIn(finalpr.START, self.request()['body'])  # also while the question waits
        self.assertEqual(self.no_reply(), 'epic-publish')
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        row = self.request()
        self.assertEqual((self.requests.creates, row['draft'], self.repo_state(),
                          path.read_text(encoding='utf-8')),
                         ([True], True, before, 'not committed\n'))
        self.assertIn('- **the epic**: `', row['body'])
        # no local data: only the number of the files and a fixed action
        self.assertIn('(files: 1)', row['body'])
        self.assertIn(f'What to do: `{finalpr.COMMIT}`', row['body'])
        for private in ('notes.txt', 'design move', str(self.git.worktree), str(Path.home()),
                        str(common.state_root())):
            self.assertNotIn(private, row['body'])
        # the local record keeps the full values
        [found] = [note for note in retry.problems(self.flow).values()
                   if (note['class'], note['state']) == (finalpr.WORKTREE, retry.OPEN)]
        self.assertEqual((found['names'], found['dirty_files']),
                         (['notes.txt', 'design move that did not land: a to b'], 1))
        self.assertIn(str(self.git.worktree), found['action'])

    def test_a_late_request_keeps_the_problem_of_the_refused_publish(self):
        """The last look opens the request from the pushed commits only, so the publish did not end."""
        self.requests.refusals = ['permission denied']
        self.go(2)
        self.assertEqual(self.no_reply(), 'epic-no-pr')
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        row = self.request()
        self.assertEqual((self.requests.creates, row['draft'], self.open_problems()),
                         ([False, True], True, [(publishretry.STEP, epic_tests.EPIC)]))
        self.assertIn('permission denied', row['body'])

    def test_a_request_that_cannot_open_is_a_problem_with_its_branch_and_reason(self):
        self.requests.refusals = ['permission denied'] * 9
        self.go(2)
        self.assertEqual(self.no_reply(), 'epic-no-pr')
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        self.assertEqual((self.requests.rows, self.info()['epic']['pr']), ([], None))
        [found] = [note for note in retry.problems(self.flow).values()
                   if (note['class'], note['state']) == (publishretry.STEP, retry.OPEN)]
        self.assertIn(autopilot_epicgit.BRANCH, found['what'])
        self.assertIn('permission denied', found['what'])
        self.assertIn(f'AP design publish --flow {self.flow}', found['action'])
        [note] = self.notes(epicdirty.NOT_OPENED)
        self.assertIn('permission denied', note['reason'])


class DraftState(EndCase):
    """`design publish` with the draft state that the driver wants, and who marked the request ready."""

    def setUp(self):
        super().setUp()
        self.merge_story_3()
        for pid in retry.problems(self.flow):
            retry.solved(self.flow, pid, 'the story is merged')

    def publish(self, **more):
        """One publish; (is the request a draft, the state in the field `final`, does the request have the
        last state)."""
        steps.publish_epic(self.flow, **more)
        info = self.info()
        return (self.request()['draft'], (info.get(finalpr.FIELD) or {}).get('state', 'none'),
                flowdone.epic_published(info))

    def test_a_draft_stays_one_while_a_problem_is_open(self):
        for _ in (1, 2):
            self.assertEqual(self.publish(close=False, draft=True), (True, finalpr.DRAFT, True))
        self.assertEqual(self.publish(close=False), (False, None, True))
        self.assertEqual(self.requests.creates, [True])
        # the driver marked it ready, so a new problem makes it a draft again
        retry.problem(self.flow, 'fix', epic_tests.EPIC, 'late', 'a late problem')
        self.assertTrue(flowend.settle(self.flow))
        self.assertTrue(self.request()['draft'])

    def test_a_publish_that_can_end_a_problem_is_not_held_by_it(self):
        for cls in (publishretry.STEP, 'network'):
            retry.problem(self.flow, cls, epic_tests.EPIC, 'publish', 'an old problem')
        self.assertEqual(flowend.blocking(self.flow, self.info()), [])

    def test_the_publish_by_hand_is_the_decision_of_a_person(self):
        self.publish(close=False, draft=True)
        self.assertEqual(self.publish(close=True), (False, finalpr.READY, True))
        retry.problem(self.flow, 'fix', epic_tests.EPIC, 'late', 'a late problem')
        self.assertTrue(flowend.settle(self.flow))
        self.assertFalse(self.request()['draft'])


class Stopped(EndCase):
    """The owner stops the flow: no request opens."""

    def test_a_stop_answer_opens_no_request(self):
        self.dirty()
        with mock.patch.object(epicdirty, 'pushed_request', return_value=({}, 'no request')):
            self.go(2)
        why, q = self.epic_ask()
        self.answer(q, STOP_FLOW)
        self.go(3)
        self.assertEqual((self.requests.creates, self.info()['state']), ([], 'stopped'))
        self.assertNotIn('result', self.info())

    def test_flow_stop_opens_no_request(self):
        with flows.edit_flow(self.flow) as info:
            info['state'] = 'stopping'
        given = {'subject': epic_tests.EPIC, 'reason': 'x', 'cause': None, 'action': None}
        self.assertFalse(epicdirty.last_request(self.flow, self.info()))
        with mock.patch.object(conductgiveup, 'stop_sessions', return_value=True):
            self.assertIsNone(flowend.end(self.conductor, given))
        self.assertEqual((self.requests.creates, self.info()['state']), ([], 'stopping'))


class GivenUp(EndCase):
    """Nobody can go on with the epic step (`flowend.end`)."""

    def setUp(self):
        super().setUp()
        conductgiveup.give_up(self.conductor, epic_tests.EPIC, 'the question has no answer', 'q1')

    def test_a_story_that_did_not_end_is_blocked_and_is_in_the_list(self):
        with flows.edit_flow(self.flow) as info:
            info['steps']['3'].update(state='queued')
            info['steps']['4'] = {'title': 'guide', 'state': 'queued', 'depends_on': ['3']}
        self.assertEqual(self.ended(2), flowdone.INCOMPLETE)
        steps = self.info()['steps']
        self.assertEqual({sid: step['state'] for sid, step in steps.items()},
                         {'1': 'done', '2': 'done', '3': 'blocked', '4': 'blocked'})
        row = self.request()
        self.assertTrue(row['draft'])
        for name in ('the epic', 'story 3'):
            self.assertIn(f'- **{name}**: `', row['body'])
        self.assertIn('Waits for it: story 4', row['body'])

    def test_a_stop_answer_during_the_end_stops_the_flow(self):
        for index, (point, creates) in enumerate((('giveup.stopped', []),
                                                  ('giveup.published', [True]))):
            if index:
                self.doCleanups()
                self.setUp()
            with self.subTest(point):
                qid = conductprompt.driver_question(
                    self.flow, 'Stop the flow, or try again?', [STOP_FLOW, 'Try again'], 'why',
                    why='start')

                def reply(name, point=point, qid=qid):
                    if name == point:
                        questions.answer(qid, choice=1)
                with mock.patch.object(common, 'crash_point', reply):
                    self.go(3)
                self.assertEqual((self.requests.creates, self.info()['state']),
                                 (creates, 'stopped'))
                self.assertNotIn('result', self.info())

    def test_a_requeue_during_the_end_keeps_the_flow_open_and_the_story_queued(self):
        for point in ('giveup.stopped', 'giveup.published'):
            with self.subTest(point):
                def requeue(name, point=point):
                    if name == point:
                        self.requeue()
                with mock.patch.object(common, 'crash_point', requeue):
                    self.assertIsNone(self.step())
                self.assertEqual((self.info()['state'], self.info()['steps']['3']['state'],
                                  self.record()['given_up']), ('active', 'queued', None))
            flows.set_step(self.flow, '3', 'blocked', reason='it failed again')
            conductgiveup.give_up(self.conductor, epic_tests.EPIC, 'no answer', 'q2')

    def test_a_list_that_waits_for_its_next_try_holds_the_end(self):
        self.requests.text_refusals = [SERVER]
        self.assertIsNone(self.step())
        self.assertEqual((self.info()['state'], len(self.requests.rows)), ('active', 1))
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        self.assertTrue(self.request()['body'].startswith(finalpr.START))
        self.assertEqual(self.requests.creates, [True])

    def test_a_temporary_error_gets_a_new_try_and_a_kill_opens_one_request(self):
        self.requests.refusals = [SERVER]
        self.assertIsNone(self.step())
        self.assertEqual((self.info()['state'], self.requests.rows), ('active', []))
        with mock.patch.object(prhost, 'remember', side_effect=Killed('remember')), \
                self.assertRaises(Killed):
            self.go(2)
        self.restart()
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        self.assertEqual((self.requests.creates, self.request()['draft']), ([True, True], True))

    def test_the_last_try_that_fails_ends_the_flow_with_one_problem(self):
        self.requests.refusals = [SERVER] * 9
        self.assertEqual(self.ended(9), flowdone.INCOMPLETE)
        self.assertEqual(self.requests.rows, [])
        [found] = [note for note in retry.problems(self.flow).values()
                   if (note['class'], note['state']) == (publishretry.STEP, retry.OPEN)]
        self.assertIn(autopilot_epicgit.BRANCH, found['what'])
        self.assertIn('502', found['what'])


if __name__ == '__main__':
    unittest.main()

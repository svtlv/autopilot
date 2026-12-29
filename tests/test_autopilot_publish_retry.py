"""publishretry: the common retry rule of a publish, for a story, the SIMPLE flow and the epic.

The classes make the passes of the conductor in this process over the fixtures of
test_autopilot_conductor_end (`EndCase`: fake story stages, a fake `gh`, fake `publish`,
`design merge` and `design publish`) and of test_autopilot_conductor_simple (`SimpleCase`). No real
pull request, runner or model starts. The real Git cases of a push or a read that fails are in
test_autopilot_steps.
"""
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductend, conductepic, conductpush, conductrec, conductstop, epicdirty, epicstory,
    flows, prhost, publishretry, questions, remotes, retry, simplestory)
import test_autopilot_conductor_end as end_tests  # noqa: E402  (no test runs twice)
import test_autopilot_conductor_simple as simple_tests  # noqa: E402
from test_autopilot_conductor_end import EPIC_PR, STOP_FLOW, TRY_AGAIN, request  # noqa: E402

SERVER = 'HTTP 502: Bad Gateway'
# what `publish` says for a failed read of the request, a failed push and a failed remote read
READ_FAILED = f'{prhost.LOOKUP_FAILED}: {SERVER} (gh exit 1); branch x: check the network'
PUSH_FAILED = 'git push failed (never forced): remote: Internal Server Error'
REMOTE_FAILED = ('cannot read the branches of origin: fatal: unable to access x: The requested '
                 'URL returned error: 502: check the network and the login, then publish again')
CLOSED_URL = request('1')


def publish_entry(flow, subject, cause):
    return retry.check(flow, publishretry.STEP, subject, cause)


def publish_problems(flow, state=retry.OPEN):
    return [n for n in retry.problems(flow).values()
            if (n['class'], n['state']) == (publishretry.STEP, state)]


def blocked_result(state, url=CLOSED_URL):
    """The result of a publish that opens no new request (`request_state`)."""
    return {'pushed': True, 'pr': None, 'request_state': state, 'request_url': url,
            'skipped': f'no new pull request: {url} of x is {state}: open it again'}


class StoryPublish(end_tests.EndCase):
    """The publish of a story."""

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, publish_retry_delay='0s')

    def entry(self):
        return publish_entry(self.flow, '1', self.story()['run_session'])

    def fails(self, text=SERVER):
        return lambda: common.die(text)

    def refused(self, out):
        """A publish that ends with no request: the pushed commit is recorded, as `publish` does."""
        def publish():
            step = self.step_info()
            session = self.story()['run_session']
            flows.record_step(
                self.flow, '1', published_sha=self.tip('1', step['worktree']),
                published_session=session, published_status='done', drop=('pr', 'pr_skipped'))
            common.emit(out)
        return publish

    def sessions(self):
        return sorted(p.name for p in (common.state_root() / 'sessions').iterdir())

    def test_temporary_errors_get_new_tries_with_no_question_and_no_new_session(self):
        autopilot_fence.limits(self, publish_retries=3, publish_retry_delay='0s')
        self.ran()
        sessions = self.sessions()
        self.publish_results = [self.fails(READ_FAILED),
                                self.refused({'pushed': False, 'pr': None,
                                              'skipped': PUSH_FAILED}),
                                self.fails(REMOTE_FAILED)]
        for _ in range(3):
            self.assertIsNone(self.advance())
            self.assertEqual((self.stage(), self.story()['ask'], self.open_questions()),
                             ('ran', None, []))
        self.assertIsNone(self.advance())
        self.assertEqual((self.stage(), len(self.publishes)), ('ci', 4))
        self.assertEqual((self.sessions(), publish_problems(self.flow)), (sessions, []))
        self.assertEqual(self.entry()['state'], 'done')

    def test_an_error_that_stays_asks_after_the_last_try_and_try_again_gives_new_tries(self):
        self.ran()
        self.publish_results = [self.fails()] * 3
        for count in (1, 2):
            self.assertIsNone(self.advance())
            self.assertEqual((self.story()['ask'], len(self.publishes)), (None, count))
        self.assertIsNone(self.advance())
        q = self.asked('publish')
        [problem] = publish_problems(self.flow)
        self.assertEqual((problem['subject'], problem['count']), ('1', 3))
        self.assertIsNone(self.advance())
        self.assertEqual(len(self.publishes), 3)  # the question waits: no more tries
        self.choose(q['qid'], TRY_AGAIN)
        self.assertIsNone(self.advance())
        self.assertEqual((self.story()['ask'], self.entry()['used']), (None, 0))
        self.assertIsNone(self.advance())
        self.assertEqual((self.stage(), len(self.publishes)), ('ci', 4))
        self.assertEqual((publish_problems(self.flow),
                          len(publish_problems(self.flow, retry.SOLVED))), ([], 1))

    def test_an_error_that_is_not_temporary_gets_no_new_try(self):
        self.ran()
        self.publish_results = [self.fails('permission denied')]
        self.assertIsNone(self.advance())
        self.asked('publish')
        self.assertEqual((len(self.publishes), self.entry()['state']), (1, 'spent'))
        [problem] = publish_problems(self.flow)
        self.assertEqual(problem['count'], 1)
        # a timer can close the question, so the action also names the requeue command
        self.assertIn(flows.requeue_command(self.flow, '1'), problem['action'])

    def test_a_restart_during_the_wait_keeps_the_count(self):
        autopilot_fence.limits(self)  # the delay of 5 minutes
        self.ran()
        sessions = self.sessions()
        self.publish_results = [self.fails()]
        self.assertIsNone(self.advance())
        self.restart()
        self.assertIsNone(self.advance())
        self.assertEqual((self.stage(), len(self.publishes), self.entry()['state'],
                          self.entry()['used']), ('ran', 1, 'waiting', 1))
        autopilot_fence.limits(self, publish_retry_delay='0s')  # it applies at the next check
        self.assertIsNone(self.advance())
        self.assertEqual((self.stage(), len(self.publishes)), ('ci', 2))
        self.assertEqual(self.sessions(), sessions)  # no new plan and no new run

    def test_a_request_closed_between_two_tries_blocks_the_story_and_a_reopened_one_merges(self):
        self.ran()
        self.only_story_1()
        for session in conductend.live_sessions(self.flow):
            self.end(session)
        self.publish_results = [self.fails(), self.refused(blocked_result('closed'))]
        self.assertIsNone(self.advance())
        self.assertIsNone(self.advance())
        step = self.step_info()
        self.assertEqual((step['state'], step['pr'], step['no_proof']),
                         ('blocked', CLOSED_URL, step['published_sha']))
        self.assertIn(conductstop.command(self.flow, '1'), step['reason'])
        self.assertEqual((self.story()['ask'], self.open_questions(),
                          publish_problems(self.flow)), (None, [], []))
        [problem] = self.problems()
        self.assertIn('run the publish command by hand', problem['action'])
        self.assertIn(CLOSED_URL, problem['action'])
        self.host_has(CLOSED_URL, headRefOid=step['published_sha'])  # the owner opens it again
        for _ in range(3):
            if self.states()['1'] == 'done':
                break
            self.conductor.step()
        self.assertEqual(self.states()['1'], 'done')

    def test_a_request_merged_without_the_commit_between_two_tries_asks(self):
        self.ran()
        self.publish_results = [self.fails(), self.refused(blocked_result('merged'))]
        self.assertIsNone(self.advance())
        self.assertIsNone(self.advance())
        self.asked('publish')
        [problem] = publish_problems(self.flow)
        self.assertEqual(problem['action'], f'run the publish command by hand: {CLOSED_URL}')
        self.assertEqual(len(self.publishes), 2)


class OneTry(end_tests.EndCase):
    """`publishretry.attempt` by itself."""

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, publish_retry_delay='0s')

    def attempt(self, *results, offline=False):
        """One try: the publish gives the next of results (a problem text, or None)."""
        left = list(results)

        def call():
            return {}, left.pop(0)

        return publishretry.attempt(self.flow, '1', 'cause', call, lambda problem: offline, 'it')

    def used(self):
        return publish_entry(self.flow, '1', 'cause')['used']

    def test_a_new_publish_after_a_success_has_all_its_tries(self):
        for _ in range(2):
            self.assertEqual([self.attempt(SERVER).kind, self.attempt(SERVER).kind,
                              self.attempt(None).kind], ['wait', 'wait', 'done'])

    def test_a_kill_in_a_try_counts_it_one_time(self):
        def killed():
            raise end_tests.Killed

        with self.assertRaises(end_tests.Killed):
            publishretry.attempt(self.flow, '1', 'cause', killed, lambda problem: False, 'it')
        self.assertEqual(self.used(), 1)
        self.assertEqual(self.attempt(None).kind, 'done')
        self.assertEqual(self.used(), 1)

    def test_a_lost_network_counts_no_try(self):
        for _ in range(4):
            self.assertEqual(self.attempt('git push failed', offline=True).kind, 'wait')
        self.assertEqual(self.used(), 0)

    def test_a_flow_that_stops_during_a_publish_counts_no_try(self):
        def call():
            with flows.edit_flow(self.flow) as info:
                info['state'] = 'stopping'
            return {}, 'permission denied'

        got = publishretry.attempt(self.flow, '1', 'cause', call, lambda problem: False, 'it')
        self.assertEqual((got.kind, self.used()), ('wait', 0))

    def test_the_read_error_of_the_remote_has_no_login(self):
        out = "fatal: unable to access 'https://me:secret@host/r.git/': error: 502"
        with mock.patch.object(common, 'run_quiet', return_value=(128, out)), \
                mock.patch.object(remotes, 'push_target', return_value=('origin', None)):
            sha, why = remotes.remote_read('.', 'origin', 'main')
        self.assertIsNone(sha)
        self.assertNotIn('secret', why)
        self.assertIn("'https://host/r.git/'", why)


class EpicPublish(end_tests.EpicHead):
    """The final publish of the epic."""

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, publish_retry_delay='0s')
        self.to_merge()
        self.others_merged()

    def merge_last(self):
        self.assertIsNone(self.conductor.step())
        return self.conductor.step()

    def asked_epic(self, why):
        self.assertEqual(self.record()['epic']['ask']['why'], why)
        [q] = self.open_questions()
        return q

    def settle(self):
        for _ in range(10):
            out = self.conductor.step()
            if out:
                return out
        self.fail('the flow did not end')

    @staticmethod
    def fails():
        """`design publish` refuses with the error of a failed read."""
        raise flows.FlowError(READ_FAILED)

    def test_a_temporary_error_of_the_final_publish_ends_with_no_question(self):
        self.epic_results = [self.fails] * 2
        self.assertIsNone(self.merge_last())
        self.assertEqual((len(self.epics), self.open_questions()), (1, []))
        self.assertEqual(self.settle()['conductor'], 'done')
        self.assertEqual((len(self.epics), publish_problems(self.flow)), (3, []))

    def test_after_the_last_try_the_epic_asks_and_try_again_gives_new_tries(self):
        self.epic_results = [self.fails] * 5
        self.assertIsNone(self.merge_last())
        self.assertIsNone(self.conductor.step())
        self.assertIsNone(self.conductor.step())
        q = self.asked_epic('epic-publish')
        [problem] = publish_problems(self.flow)
        self.assertEqual((problem['subject'], problem['count']), (epicstory.EPIC_ID, 3))
        self.assertIsNone(self.conductor.step())
        self.assertEqual(len(self.epics), 3)
        self.answer(q, TRY_AGAIN)
        self.assertEqual(self.settle()['conductor'], 'done')
        self.assertEqual((len(self.epics), publish_problems(self.flow)), (6, []))

    def test_a_publish_by_hand_solves_the_open_problem(self):
        retry.problem(self.flow, publishretry.STEP, epicstory.EPIC_ID, 'cause', 'it did not end')
        with flows.edit_flow(self.flow) as info:
            info['epic'].update(pr=EPIC_PR, published_at=common.now(), published_all=True)
        self.assertIsNone(conductepic.open_request(self.flow, flows.load_flow(self.flow)))
        self.assertEqual((publish_problems(self.flow), self.epics), ([], []))

    def test_a_closed_final_request_asks_the_owner_with_its_link(self):
        self.epic_results = [lambda: blocked_result('closed', EPIC_PR)]
        self.assertIsNone(self.merge_last())
        q = self.asked_epic('epic-user')
        self.assertEqual(q['options'], [STOP_FLOW, TRY_AGAIN])
        [problem] = publish_problems(self.flow)
        self.assertEqual(problem['action'], 'open the request again or a new one, or run the '
                                            f'publish command by hand: {EPIC_PR}')


class PushedPublish(end_tests.EpicHead):
    """The publish of the request from the pushed commits (`epicdirty.from_pushed`)."""

    def test_a_server_error_of_the_read_of_the_pushed_head_waits_for_a_new_try(self):
        info = flows.load_flow(self.flow)
        with mock.patch.object(remotes, 'remote_read',
                               return_value=(None, f'remote: {SERVER}\nfatal: it ended')):
            got = epicdirty.from_pushed(self.flow, info)
        self.assertEqual(got.kind, publishretry.WAIT)
        entry = publish_entry(self.flow, epicstory.EPIC_ID, publishretry.epic_cause(info))
        self.assertEqual((entry['state'], entry['used']), ('waiting', 1))
        self.assertEqual(retry.problems(self.flow), {})  # no problem before the last try


class NoDrafts(unittest.TestCase):
    """The error of a host or a tool with no draft requests."""

    def test_the_line_stays_in_the_reason_of_a_failed_create(self):
        for host, output in (
                ('github', 'pull request create failed: GraphQL: Draft pull requests are not '
                           'supported in this repository. (createPullRequest)'),
                ('gitlab', 'unknown flag: --draft\n\nUsage:  glab mr create [flags]\n  -h, --help')):
            with self.subTest(host=host), \
                    mock.patch.object(common, 'run_quiet', return_value=(1, output)):
                pr, why = prhost.create_pr('.', host, f'https://{host}.com/o/r.git', 'b', 'main',
                                           'title', 'body', True)
                self.assertIsNone(pr)
                self.assertTrue(prhost.no_drafts(why), why)
        self.assertFalse(prhost.no_drafts('pull request not created: HTTP 502: Bad Gateway'))


class SimplePublish(simple_tests.SimpleCase):
    """The publish of a SIMPLE flow."""

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, publish_retry_delay='0s')
        os.environ.pop(conductend.SWITCH, None)
        self.publishes, self.results = 0, []
        conductrec.update_story(self.flow, simplestory.SIMPLE_ID, stage='publish',
                                run_session='run-1', published=None)
        patcher = mock.patch.object(conductpush, 'publish_story', self.fake_publish_story)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_publish_story(self, flow, sid, session, wt, title=None, body_file=None, at_end=False):
        self.publishes += 1
        return self.results.pop(0)

    def test_a_temporary_error_gets_new_tries_and_the_last_one_asks(self):
        self.results = [({}, SERVER)] * 6
        for count in (1, 2, 3):
            self.assertIsNone(self.step())
            self.assertEqual(self.publishes, count)
        ask = self.story()['ask']
        self.assertEqual(ask['why'], 'publish')
        [q] = flows.flow_questions(self.flow)
        questions.answer(q['qid'], choice=q['options'].index(TRY_AGAIN) + 1)
        self.assertIsNone(self.step())  # new tries, then the question clears
        self.assertIsNone(self.step())
        self.assertEqual((self.publishes, self.story()['ask']), (4, None))

    def test_a_free_reply_also_gives_new_tries(self):
        self.results = [({}, 'permission denied')] * 2
        self.assertIsNone(self.step())
        [q] = flows.flow_questions(self.flow)
        questions.answer(q['qid'], text='I logged in again, go on')
        self.assertIsNone(self.step())
        self.assertIsNone(self.step())
        self.assertEqual(self.publishes, 2)


if __name__ == '__main__':
    unittest.main()

"""finalpr: the draft state and the marked part of the final request, on a GitHub and on a GitLab.

Each test calls `finalpr.apply` in this process for a flow with three stories. The host is
`FakeRequest` of autopilot_fakegh: one request that keeps its state. No process starts but Git, and
no real pull request opens. The ends of a SIMPLE flow that call it are in
test_autopilot_conductor_simple (`FailedRun` and `LaterEnd`).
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
    common, conductpr, conductpush, conductrec, finalpr, flowdone, flows, prhost, retry)
from autopilot_fakegh import FakeRequest  # noqa: E402
from test_autopilot_flowwatch import FlowState  # noqa: E402

TEXT = 'The digest platform\n\nIt sends one digest.\n'  # what the publish and a person wrote
SERVER = 'HTTP 502: Bad Gateway'
NO_DRAFTS = 'GraphQL: Draft pull requests are not supported in this repository.'


class Killed(BaseException):
    """A kill at a crash point."""


class Rules:
    """The rules of the final request. A subclass names the tool of its host."""

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, publish_retry_delay='0s', publish_retries='2')
        self.flow = flows.start_flow('complex', 'build the platform', str(self.repo))['flow']
        with flows.edit_flow(self.flow) as info:
            info['steps'] = {
                '1': {'title': 'store', 'state': 'blocked', 'depends_on': []},
                '2': {'title': 'reader', 'state': 'blocked', 'depends_on': ['1']},
                '3': {'title': 'guide', 'state': 'blocked', 'depends_on': ['2']},
                '4': {'title': 'logo', 'state': 'done', 'depends_on': ['1']}}

    def request(self, **fields):
        self.host = FakeRequest(self, self.TOOL, **{'text': TEXT, **fields})
        return self.host

    def problem(self, subject='1', what='the run failed', cls='ci', **fields):
        """An open problem of the flow. Its cause is its class and what happened."""
        retry.problem(self.flow, cls, subject, what.replace(' ', '-'), what,
                      **{'tries': (1000.0, 1766570400.0), 'action': 'AP resume s1', **fields})

    def apply(self, **more):
        return finalpr.apply(self.flow, self.host.url,
                             flowdone.open_problems(flows.load_flow(self.flow)), **more)

    def solve(self):
        for pid in retry.problems(self.flow):
            retry.solved(self.flow, pid, 'a later try worked')

    def end(self):
        """The flow ended one time and is open again."""
        with flows.edit_flow(self.flow) as info:
            info['ends'] = (info.get('ends') or 0) + 1

    def final(self):
        """The field `final` of flow.json: its `state`, or `none` with no field."""
        saved = flows.load_flow(self.flow).get(finalpr.FIELD)
        if saved is None:
            return 'none'
        self.assertEqual(saved['url'], self.host.url)
        return saved['state']

    def own_problems(self):
        return [found for found in retry.problems(self.flow).values()
                if flowdone.about_request(found)]

    def marked(self):
        """The marked part. It is at the top, one time, and the other text is as it was."""
        text = self.host.text
        self.assertTrue(text.startswith(f'{finalpr.START}\n**Do not merge yet.**'), text)
        self.assertEqual((text.count(finalpr.START), text.count(finalpr.END)), (1, 1))
        part, _, rest = text.partition(finalpr.END)
        self.assertEqual(rest, f'\n\n{TEXT}')
        return part

    # --------------------------------------------------------------------------------------------

    def test_open_problems_make_a_draft_with_their_list(self):
        self.request()
        self.problem(names=['tests / macos', 'lint'])
        self.problem('epic', 'the epic conflicts with its base', tries=(), action=None)
        self.assertTrue(self.apply())
        part = self.marked()
        first, second = part.split('\n- ')[1:]
        self.assertEqual(first.splitlines(), [
            '**story 1**: `the run failed` (`tests / macos`, `lint`)',
            '  - Tries: 2, the last one at 2025-12-24 10:00 UTC',
            '  - Waits for it: story 2, story 3',  # story 4 is done
            '  - What to do: `AP resume s1`'])
        self.assertEqual(second.split('\n\n')[0].splitlines(), [
            '**the epic**: `the epic conflicts with its base`', '  - Tries: none'])
        self.assertEqual((self.host.writes, self.host.draft, self.final()),
                         (['text', 'draft'], True, finalpr.DRAFT))
        self.assertTrue(self.apply())  # the same problems: no second write
        self.assertEqual(self.host.writes, ['text', 'draft'])

    def test_the_problem_of_a_story_names_the_stories_that_wait_one_time(self):
        self.request()
        self.problem(cls=conductrec.STORY, names=['2'])
        self.assertTrue(self.apply())
        self.assertIn('`the run failed`\n', self.marked())

    def test_a_new_list_replaces_only_the_marked_part(self):
        self.request()
        self.problem()
        self.assertTrue(self.apply())
        self.host.text = 'A line of a person.\r\n' + self.host.text.replace('\n', '\r\n')
        self.solve()
        self.problem('2', 'the plan failed')
        self.assertTrue(self.apply())
        part, _, rest = self.host.text.partition(finalpr.END)
        self.assertIn('the plan failed', part)
        self.assertNotIn('the run failed', self.host.text)
        self.assertEqual((self.host.text.count(finalpr.START), rest),
                         (1, '\n\nA line of a person.\r\n' + TEXT.replace('\n', '\r\n')))

    def test_no_problem_removes_the_part_and_makes_the_request_ready(self):
        self.request()
        self.problem()
        self.assertTrue(self.apply())
        self.solve()
        self.host.writes.clear()
        self.assertTrue(self.apply())
        self.assertEqual((self.host.writes, self.host.draft, self.host.text, self.final()),
                         (['ready', 'text'], False, TEXT, 'none'))
        reads = self.host.reads
        self.assertTrue(self.apply())  # the driver has no mark on the request: no call
        self.assertEqual(self.host.reads, reads)

    def test_the_mark_of_a_reused_draft_goes_when_the_request_becomes_ready(self):
        self.request()
        self.problem()
        self.assertTrue(self.apply())
        with flows.edit_flow(self.flow) as info:
            info['publish'] = {'stayed_draft': True}
        self.solve()
        self.assertTrue(self.apply())
        self.assertEqual((self.host.draft, flows.load_flow(self.flow)['publish']), (False, {}))

    def test_a_request_that_must_stay_a_draft_loses_the_part_only(self):
        self.request(draft=True)
        self.problem()
        self.assertTrue(self.apply())
        self.solve()
        self.assertTrue(self.apply(keep_draft=True))
        self.assertEqual((self.host.writes, self.host.draft, self.host.text),
                         (['text', 'text'], True, TEXT))

    def test_a_merged_or_closed_request_stays_as_it_is(self):
        self.request()
        self.problem()
        for state in ('merged', 'closed'):
            with self.subTest(state=state):
                self.host.state = state
                self.assertTrue(self.apply())
        self.host.state = 'open'
        self.assertTrue(self.apply())
        self.solve()
        self.host.writes.clear()
        self.host.state = 'merged'
        self.assertTrue(self.apply())
        self.assertEqual((self.host.writes, self.own_problems()), ([], []))

    def test_a_host_with_no_drafts_keeps_a_normal_request_with_the_part(self):
        self.request().errors['draft'] = NO_DRAFTS
        self.problem()
        self.assertTrue(self.apply())
        self.marked()
        self.assertEqual((self.host.draft, self.final(), self.own_problems()),
                         (False, finalpr.NO_DRAFTS, []))
        self.solve()
        self.assertTrue(self.apply())
        self.assertEqual((self.host.text, self.host.writes), (TEXT, ['text', 'text']))

    def test_a_request_that_a_person_marked_ready_stays_as_it_is(self):
        self.request()
        self.problem()
        self.assertTrue(self.apply())
        self.host.draft = False  # the person
        self.host.writes.clear()
        self.problem('2', 'the plan failed')
        for _ in range(2):
            self.assertTrue(self.apply())
            self.assertEqual((self.host.writes, self.final()), ([], finalpr.READY))
        self.solve()  # then `Do not merge yet` is not true any more
        self.assertTrue(self.apply())
        self.assertEqual((self.host.writes, self.host.text), (['text'], TEXT))

    def test_a_temporary_error_gets_a_new_try_of_what_is_left(self):
        self.request().errors.update(read=[SERVER], text=[SERVER], ready=[SERVER])
        self.problem()
        self.assertEqual([self.apply() for _ in range(3)], [False, False, True])
        self.marked()
        self.assertEqual((self.host.writes, self.host.draft), (['draft', 'text'], True))
        self.solve()
        self.host.writes.clear()
        self.assertEqual([self.apply() for _ in range(2)], [False, True])
        self.assertEqual((self.host.writes, self.host.text), (['ready', 'text'], TEXT))
        self.assertEqual(self.own_problems(), [])

    def test_after_the_last_try_a_problem_stays_and_a_later_end_does_the_work(self):
        self.request(draft=True).errors['read'] = SERVER  # the publish opened it as a draft
        self.problem()
        self.assertEqual([self.apply() for _ in range(3)], [False, False, True])
        self.assertTrue(self.apply())  # no more try in this end
        [own] = self.own_problems()
        self.assertEqual((own['state'], own['subject'], own['count']), (retry.OPEN, 'epic', 3))
        self.assertIn(self.host.url, own['action'])
        self.assertEqual((self.host.writes, self.host.text), ([], TEXT))
        self.end()
        self.host.errors.clear()
        for pid, found in retry.problems(self.flow).items():
            if not flowdone.about_request(found):  # the only problem now: it makes no draft
                retry.solved(self.flow, pid, 'a later try worked')
        self.assertTrue(self.apply())
        self.assertEqual((self.host.draft, self.host.text), (False, TEXT))
        self.assertEqual([found['state'] for found in self.own_problems()], [retry.SOLVED])

    def test_an_error_that_is_not_temporary_ends_the_tries(self):
        self.request().errors['draft'] = 'not allowed'
        self.problem()
        self.assertTrue(self.apply())
        self.marked()
        self.assertEqual((self.host.draft, self.final(), len(self.own_problems())), (False, None, 1))

    def test_a_done_flow_counts_its_tries_too(self):
        """`AP publish` of the owner ended the flow, and the conductor writes the request after it."""
        self.request().errors['draft'] = 'not allowed'
        self.problem()
        with flows.edit_flow(self.flow) as info:
            info['state'] = 'done'
        self.assertTrue(self.apply())
        self.assertEqual(len(self.own_problems()), 1)

    def test_a_ready_write_of_the_driver_is_no_decision_of_a_person(self):
        self.request()
        self.problem()
        self.assertTrue(self.apply())
        self.solve()
        self.host.errors['text'] = 'HTTP 422: Validation Failed'
        self.assertTrue(self.apply())  # ready, but the part stays
        self.assertFalse(self.host.draft)
        self.host.errors.clear()
        self.end()
        self.problem('2', 'the plan failed')
        self.assertTrue(self.apply())
        self.assertIn('the plan failed', self.marked())
        self.assertEqual((self.host.draft, self.final()), (True, finalpr.DRAFT))

    def test_a_kill_at_each_step_repeats_no_write(self):
        self.request()
        self.problem()
        for points, writes in ((('finalpr.text', 'finalpr.draft'), ['text', 'draft']),
                               (('finalpr.ready', 'finalpr.cleared'), ['ready', 'text'])):
            for point in points:
                def kill(name, point=point):
                    if name == point:
                        raise Killed(name)
                with self.subTest(point=point), self.assertRaises(Killed), \
                        mock.patch.object(common, 'crash_point', kill):
                    self.apply()
            self.assertTrue(self.apply())
            self.assertEqual(self.host.writes, writes)
            self.host.writes.clear()
            self.solve()
        self.assertEqual((self.host.draft, self.host.text, self.final()), (False, TEXT, 'none'))

    def test_a_held_flow_and_a_lost_network_write_nothing(self):
        self.request()
        self.problem()
        for state in flows.HELD_STATES:
            with self.subTest(state=state):
                with flows.edit_flow(self.flow) as info:
                    info['state'] = state
                self.assertEqual({self.apply() for _ in range(3)}, {False})  # no try counts
                self.assertEqual((self.host.reads, self.host.writes, self.own_problems()),
                                 (0, [], []))
        with flows.edit_flow(self.flow) as info:
            info['state'] = 'active'
        self.host.errors['read'] = 'dial tcp: no route to host'
        with mock.patch.object(conductpush, 'no_network', return_value=True):
            self.assertEqual({self.apply() for _ in range(5)}, {False})  # no try counts
        self.host.errors.clear()
        self.assertTrue(self.apply())
        self.assertTrue(self.host.draft)

    def test_no_secret_no_mention_and_no_mark_of_a_part_goes_into_the_text(self):
        self.request()
        self.problem(what=f'token=abc123 @team `x` {finalpr.END} closes #12',
                     names=['https://me:pa55@host/r.git'],
                     action=f'AP run --api-key k3y {finalpr.START}')
        self.assertTrue(self.apply())
        part = self.marked()
        for secret in ('abc123', 'pa55', 'k3y'):
            self.assertNotIn(secret, self.host.text)
        self.assertIn("`token=<set> @team 'x' <! -- /autopilot:problems --> closes #12`", part)
        self.solve()
        self.assertTrue(self.apply())
        self.assertEqual(self.host.text, TEXT)

    def test_a_long_list_stays_inside_the_limit(self):
        self.request()
        for n in range(60):
            self.problem(what=f'check {n} ' + 'x' * 180, names=[f'job {i}' for i in range(9)])
        self.assertTrue(self.apply())
        part = self.marked()
        self.assertLessEqual(len(part) + len(finalpr.END), conductpr.LIMIT)
        shown = part.count('**story 1**')
        self.assertTrue(0 < shown < 60, shown)
        self.assertIn(finalpr.MORE.format(60 - shown), part)
        self.assertIn('`job 4` and 4 more)', part)


class OnGitHub(Rules, FlowState):
    TOOL = 'gh'


class OnGitLab(Rules, FlowState):
    TOOL = 'glab'


class OldTool(unittest.TestCase):

    def test_a_tool_with_no_option_for_drafts_has_no_drafts(self):
        for tool, option in (('github', '--undo'), ('gitlab', '--draft')):
            said = f'unknown flag: {option}\n\nUsage:  pr ready [<number>]\n\nFlags:\n  --help'
            with self.subTest(tool=tool), \
                    mock.patch.object(common, 'run_quiet', return_value=(1, said)):
                why = prhost.set_draft('.', tool, 'https://github.com/o/r/pull/7', True)
                self.assertTrue(prhost.no_drafts(why), why)


if __name__ == '__main__':
    unittest.main()

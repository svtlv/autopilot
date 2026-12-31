"""conductepic: the gate before `done` (Story 14, Part B): the base into `epic/<slug>`, the final
pull request, and the end of the flow only when that request can merge.

The classes start no conductor process. They make the passes of the conductor in this process over
the fixture of test_autopilot_conductor_end (`EndCase`: fake story stages, fake decision models,
the fake `gh` of the host checks), with a real epic worktree and a bare remote
(`autopilot_epicgit`): the base, the merge and the push are real Git. `design publish` is the fake
of `EndCase` (it writes the request into flow.json). A model works by hand: the test does what a
fix does in Git and writes the result of its decision. `wake.deliver` must never be called.
"""
import inspect
import json
from pathlib import Path
import subprocess
import sys
import time
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    backlog, cihost, ciwait, common, conductasks, conductend, conductepic, conductepicask,
    conductepicpush, conductfix, conductpr, conductprompt, conductpush, conductrec, decidecheck,
    epicdirty, epicready, epicstage, epicstory, epicsync, finalpr, flowdone, flowend, flows, journal,
    mergedrequest, openmerge, prhost, publishretry, publishwrites, qcontext, questions, remotes,
    reportfacts, retry, steps)
import autopilot_epicgit  # noqa: E402
import autopilot_fakegh  # noqa: E402
import test_autopilot_conductor_end as end_tests  # noqa: E402  (no test runs twice)
from test_autopilot_conductor_end import EPIC_PR, TRY_AGAIN, run_check  # noqa: E402

# before `EndCase` patches them
REAL_SYNC, REAL_REMOTE_SHA, REAL_AHEAD = epicsync.sync, remotes.remote_sha, epicstory.ahead
REAL_PUBLISH = steps.publish_epic
CI, MERGE, EPIC = conductfix.CI, conductfix.MERGE, epicstory.EPIC_ID
DONE = {'flow': None, 'conductor': 'done'}


class GateCase(end_tests.EndCase):
    """Each story is done and merged, each session ended: the epic gate is next."""

    def setUp(self):
        super().setUp()
        self.git = autopilot_epicgit.build(self, pr=None)
        for target, name, value in ((epicsync, 'sync', REAL_SYNC),
                                    (remotes, 'remote_sha', REAL_REMOTE_SHA),
                                    (epicstory, 'ahead', REAL_AHEAD)):
            patcher = mock.patch.object(target, name, value)  # real Git for the gate
            patcher.start()
            self.addCleanup(patcher.stop)
        self.set_done(self.flow, '1', '2', '3')
        for session in conductend.live_sessions(self.flow):
            self.end(session)

    def step(self):
        return self.conductor.step()

    def go(self, count):
        """count passes; the result of the last one."""
        out = None
        for _ in range(count):
            out = self.step()
        return out

    def settle(self, limit=10):
        """Passes until one gives a result (the flow ends); the result."""
        for _ in range(limit):
            out = self.step()
            if out is not None:
                return out
        self.fail(f'the conductor made {limit} passes and the flow did not end')

    def head_checks(self, *rows, **fields):
        """The answer of the host for the head of `epic/<slug>` now, or for `head`."""
        self.answer_file.write_text(
            autopilot_fakegh.answer(*rows, **{'head': self.git.head(), **fields}))

    def epic_ci(self):
        return conductrec.story(self.record(), EPIC)['ci']

    def head_record(self):
        """The CI record of the head of `epic/<slug>`."""
        return conductrec.commit(self.record(), self.git.head())

    def is_done(self, out):
        self.assertEqual(out, {'flow': self.flow, 'conductor': 'done'})
        self.assertEqual(flows.load_flow(self.flow)['state'], 'done')

    def is_open(self):
        """The flow is active and `reopened`: nothing counts it finished, and no question waits."""
        info = flows.load_flow(self.flow)
        self.assertEqual(info['state'], 'active')
        self.assertTrue(info.get('reopened'))
        self.assertEqual(self.open_questions(), [])

    def epic_ask(self):
        """The open question of the epic step, with the recommended option of its `why`."""
        ask = self.record()['epic']['ask']
        [q] = self.open_questions()
        self.assertEqual(q['qid'], ask['qid'])
        self.assertEqual((q['kind'], (q['recommend'] or {}).get('summary')),
                         ('question', None if ask['why'] == 'epic-user' else TRY_AGAIN))
        return ask['why'], q

    def killed(self, target, name):
        """One pass in which target.name does its whole effect, and the kill comes before the next
        write; then a new conductor."""
        real = getattr(target, name)

        def call(*args, **kwargs):
            real(*args, **kwargs)
            raise end_tests.Killed(name)
        with mock.patch.object(target, name, call), self.assertRaises(end_tests.Killed):
            self.step()
        self.restart()

    def merge_commits(self):
        return int(autopilot_epicgit.git(self.git.worktree, 'rev-list', '--merges', '--count',
                                         'HEAD'))

    def ref(self, event):
        [ref] = self.decisions(event)
        return ref


class Ready(GateCase):
    """The flow is `done` only when the final request can merge."""

    def test_the_base_moved_with_no_conflict_is_merged_pushed_and_the_flow_is_done(self):
        base = self.git.move_base({'base.txt': 'x\n'})
        self.head_checks(run_check('SUCCESS'))
        self.assertIsNone(self.step())  # the sync, the publish and the first read of the request
        self.assertEqual((len(self.epics), self.merge_commits()), (1, 1))
        self.assertEqual(self.git.remote_head(), self.git.head())  # pushed
        autopilot_epicgit.git(self.git.worktree, 'merge-base', '--is-ancestor', base,
                              self.git.remote_head())
        self.assertEqual(self.epic_closes, [False])  # the conductor closes the flow, not the publish
        self.is_open()  # not done yet: the request has no result for this head
        self.assertEqual(self.epic_ci()['sha'], self.git.head())
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.step())
        self.assertEqual((len(self.epics), self.merge_commits()), (1, 1))  # nothing twice
        self.assertEqual(autopilot_epicgit.git(self.git.worktree, 'ls-remote', 'origin',
                                               f'refs/heads/{self.branch}').split()[0], base)
        self.assertEqual(len(self.notes(conductepic.BASE_MERGED)), 1)
        self.assertEqual(self.notes(conductepic.READY)[0]['reason'],
                         f'{EPIC_PR}: passed')  # the note names the request
        self.assertEqual(self.record()['epic']['pr'], EPIC_PR)

    def test_the_flow_is_not_done_while_the_checks_run_and_a_merge_state_that_is_unknown_waits(self):
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.go(3)
        self.is_open()
        self.head_checks(run_check('SUCCESS'), merge='unknown')  # the host has no merge state yet
        self.go(2)
        self.is_open()
        self.assertEqual(self.notes(conductepic.WAITING)[0]['text'], conductepic.WAITING)
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.step())

    def test_no_checks_with_a_clean_merge_state_is_ready_and_a_none_during_unknown_is_not(self):
        self.head_checks(merge='unknown')  # no checks, and no merge state: proves nothing
        self.go(3)
        self.is_open()
        self.head_checks(merge='clean')  # no checks, a clean state
        self.is_done(self.step())

    def test_a_missing_tool_is_never_ready(self):
        autopilot_fence.limits(self, host_retries=1)
        self.tool = False
        self.go(4)
        self.assertEqual(self.epic_ask()[0], 'epic-user')
        self.assertEqual((self.head_record()['result'], self.notes(conductepic.READY)),
                         ('unknown', []))
        self.assertEqual(flows.load_flow(self.flow)['state'], 'active')

    def test_a_lost_network_keeps_the_flow_open_with_no_question(self):
        self.answer_file.write_text('error')  # the host cannot be read
        with mock.patch.dict('os.environ', {'AUTOPILOT_NET_CHECK': 'off'}):
            self.go(4)
        self.is_open()
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())

    def assert_network_end(self, tick, cause):
        """Passes with no network until `network_wait` is over: the problem and `epic-publish`."""
        with self.network_off():
            for minutes in (0, 20, 20):
                tick(minutes)
                self.assertIsNone(self.step())
                self.is_open()
            tick(20)
            self.assertIsNone(self.step())
        why, q = self.epic_ask()
        note = self.network_problem('epic', cause)
        self.assertEqual((why, note['state'], note['action']),
                         ('epic-publish', 'open', f'AP design publish --flow {self.flow}'))
        self.answer(q, TRY_AGAIN)
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual((self.network_problem('epic', cause)['state'], self.network_waits()),
                         ('solved', {}))

    def test_a_publish_with_no_network_ends_the_wait_with_the_question(self):
        def refuse():
            raise flows.FlowError('git push failed')
        tick, self.epic_results = self.clock(), [refuse] * 4
        with mock.patch.object(epicsync, 'sync', self.fake_sync):  # its last read is not due yet
            self.assert_network_end(tick, 'publish')

    def test_a_base_sync_with_no_network_ends_the_wait_with_the_question(self):
        tick, tries = self.clock(), []

        def sync(flow, info, take_base=True):
            tries.append(1)
            if len(tries) <= 4:
                raise flows.FlowError('cannot read the branches of origin')
            return REAL_SYNC(flow, info, take_base=take_base)
        with mock.patch.object(epicsync, 'sync', sync):
            self.assert_network_end(tick, 'merge')

    def test_a_held_flow_gets_no_base_merge_and_no_publish_of_the_epic(self):
        self.git.move_base({'base.txt': 'x\n'})
        before = (self.git.head(), self.git.remote_head())
        for state in flows.HELD_STATES:
            with self.subTest(state=state):
                with flows.edit_flow(self.flow) as info:
                    info['state'] = state
                self.assertIsNone(conductepic.epic(self.conductor, flows.load_flow(self.flow)))
                self.assertEqual((self.epics, self.git.head(), self.git.remote_head()),
                                 ([], *before))

    def test_a_stop_of_the_flow_during_the_gate_leaves_the_request_as_it_is(self):
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.go(2)
        with flows.edit_flow(self.flow) as info:
            info['state'] = 'stopping'
        before = (len(self.epics), self.git.remote_head(), self.epic_ci())
        self.assertIsNone(conductepic.epic(self.conductor, flows.load_flow(self.flow)))
        self.assertEqual((len(self.epics), self.git.remote_head(), self.epic_ci()), before)
        self.assertEqual(flows.load_flow(self.flow)['state'], 'stopping')

    def test_a_live_session_holds_the_end_with_one_note_and_no_question(self):
        live = self.session('20261210-230000-run-live', 'run', '3', self.repo)
        self.head_checks(run_check('SUCCESS'))
        self.go(4)
        self.is_open()
        [note] = self.notes(flowend.CLOSE_WAITS)
        self.assertEqual(note['reason'], f'live sessions: {live}')
        self.end(live)
        self.is_done(self.step())

    def test_an_end_that_waits_reads_the_proof_once_for_each_poll(self):
        live = self.session('20261210-230000-run-live', 'run', '3', self.repo)
        self.head_checks(run_check('SUCCESS'))
        tick = self.clock()
        with mock.patch.object(prhost, 'proof', wraps=prhost.proof) as proof:
            self.go(2)  # the publish and the result of the checks: the end waits for the session
            self.assertTrue(proof.call_count)
            with mock.patch.object(ciwait, 'POLL_S', 3600):
                self.go(1)  # this pass can be the first one after the start of the wait
                before = proof.call_count
                self.go(4)
                self.end(live)
                self.assertIsNone(self.step())  # the next try is not due
                self.assertEqual(proof.call_count, before)
                tick(60)
                self.is_done(self.step())
                self.assertEqual(proof.call_count, before + 1)

    def test_a_ready_request_closes_the_flow_and_drops_an_open_question(self):
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.go(2)
        self.assertIsNone(conductepicask.ask_epic(self.conductor, 'epic-publish'))
        self.assertIsNone(self.step())
        self.epic_ask()  # it waits for its answer, and the gate reads the request
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.step())
        self.assertEqual((self.record()['epic']['ask'], self.open_questions()), (None, []))


class Base(GateCase):
    """The base moves while the gate waits."""

    def test_the_base_moves_again_during_the_checks_and_the_checks_start_again(self):
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.go(2)
        first = self.epic_ci()['sha']
        self.git.move_base({'base.txt': 'x\n'})
        self.assertIsNone(self.step())  # the merge: a new head, so a new CI record
        self.assertNotEqual(self.epic_ci()['sha'], first)
        self.assertEqual((self.epic_ci()['sha'], self.merge_commits()), (self.git.head(), 1))
        self.is_open()  # the checks of the old head are no result for the new one
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.merge_commits(), 1)

    def test_the_base_is_read_once_for_each_poll_while_the_checks_run(self):
        self.head_checks(run_check(status='IN_PROGRESS'))
        with mock.patch.object(ciwait, 'POLL_S', 3600), \
                mock.patch.object(epicsync, 'sync', wraps=REAL_SYNC) as sync:
            self.go(6)
            self.assertEqual(sync.call_count, 1)  # the passes in between read no remote
            self.assertEqual(self.record()['epic']['synced']['head'], self.git.head())
            # the base moves, but the poll is not due and the head is the same: no sync yet
            self.git.move_base({'base.txt': 'x\n'})
            self.assertIsNone(self.step())
            self.assertEqual(sync.call_count, 1)
        with mock.patch.object(ciwait, 'POLL_S', 0), \
                mock.patch.object(epicsync, 'sync', wraps=REAL_SYNC) as sync:
            self.assertIsNone(self.step())  # a poll is due: the base comes in
            self.assertEqual((sync.call_count, self.merge_commits()), (1, 1))
        with mock.patch.object(ciwait, 'POLL_S', 3600), \
                mock.patch.object(epicsync, 'sync', wraps=REAL_SYNC) as sync:
            self.go(3)
            self.assertEqual(sync.call_count, 0)  # the head is the one that was synced

    def test_a_passed_result_of_the_old_head_does_not_count_for_the_new_head(self):
        self.head_checks(run_check('SUCCESS'))
        self.go(1)
        old = self.git.head()
        self.git.move_base({'base.txt': 'x\n'})
        self.answer_file.write_text(autopilot_fakegh.answer(run_check('SUCCESS'), head=old))
        self.go(3)  # the host still shows the old head: it lags behind the push
        self.is_open()
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.step())

    def test_a_conflict_with_the_base_starts_one_decision_that_merges_and_pushes_it(self):
        self.git.move_base({'README.md': 'base text\n'})
        self.git.work({'README.md': 'epic text\n'})
        self.assertIsNone(self.step())  # the merge stops on the conflict, and stays open
        self.assertEqual((self.epics, self.git.merge_open()), ([], True))  # no request yet
        ref = self.ref(MERGE)
        self.assertEqual(self.decision(ref)['subject'], {'story': EPIC})
        self.assertIsNone(self.step())
        self.assertEqual(self.decisions(MERGE), [ref])  # one decision, found again
        self.git.model_merges(resolve={'README.md': 'both\n'})
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'merged the base and pushed'})
        self.assertIsNone(self.step())  # the driver checked the fix
        self.assertEqual(len(self.notes(conductepic.CONFLICT_FIXED)), 1)
        self.assertEqual(conductfix.used(conductfix.entry_of(
            conductrec.story(self.record(), EPIC), MERGE)), 0)  # a new cycle
        self.head_checks(run_check('SUCCESS'))
        self.assertIsNone(self.step())  # the publish
        self.assertEqual(self.decisions(MERGE), [ref])
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.step())
        self.assertEqual(self.git.remote_head(), self.git.head())

    def test_the_fix_goes_on_with_a_story_left_and_the_gate_asks_its_limit_question(self):
        autopilot_fence.limits(self, decision_retry_delay='0s', fix_retries=0)  # one attempt
        self.git.move_base({'README.md': 'base text\n'})
        self.git.work({'README.md': 'epic text\n'})
        self.step()
        ref = self.ref(MERGE)
        with flows.edit_flow(self.flow) as info:  # a change gives the epic one more story
            info['steps']['3'].update(state='queued')
        self.assertTrue(openmerge.base_first(self.flow))
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'the merge is still open'})
        self.assertIsNone(self.step())
        entry = conductfix.entry_of(conductrec.story(self.record(), EPIC), MERGE)
        self.assertEqual((entry['exhausted'], self.epic_fields().get('ask')), (True, None))
        self.assertFalse(openmerge.base_first(self.flow))  # the story merges go on
        self.set_done(self.flow, '3')
        for session in conductend.live_sessions(self.flow):
            self.end(session)
        self.go(2)
        self.assertEqual(self.epic_ask()[0], MERGE)

    def test_a_conflict_that_the_host_reports_goes_to_the_same_decision(self):
        self.head_checks(run_check('SUCCESS'), merge='conflict')
        self.go(3)
        ref = self.ref(MERGE)
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'merged the base'})
        self.head_checks(run_check('SUCCESS'))  # the host sees no conflict now
        self.is_done(self.settle())
        self.assertEqual(self.decisions(MERGE), [ref])


class SyncRetry(GateCase):
    """A temporary server error of the push or of the fetch of the base merge gets new tries."""

    SERVER = 'HTTP 502: Bad Gateway'

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, publish_retry_delay='0s')
        self.hook = self.git.remote / 'hooks' / 'pre-receive'
        self.head_checks(run_check(status='IN_PROGRESS'))

    def refuse_pushes(self):
        self.hook.write_bytes(b'#!/bin/sh\necho "Internal Server Error" >&2\nexit 1\n')
        self.hook.chmod(0o755)

    def server_error(self):
        raise flows.FlowError(self.SERVER)

    def problems(self, state=retry.OPEN):
        return sorted(note['cause'].split('-')[0] for note in retry.problems(self.flow).values()
                      if (note['class'], note['state']) == (publishretry.STEP, state))

    def test_the_commit_of_a_publish_whose_push_failed_is_pushed_under_the_rule(self):
        def push_failed():  # `design publish` commits the move of the design, then its push fails
            self.git.work({'moved.md': 'design\n'}, push=False)
            self.refuse_pushes()
            self.server_error()

        self.epic_results = [push_failed]
        self.go(2)
        self.is_open()  # no question
        self.assertNotEqual(self.git.remote_head(), self.git.head())
        self.hook.unlink()
        self.assertIsNone(self.step())
        self.assertEqual(self.git.remote_head(), self.git.head())
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.problems(), [])

    def test_an_error_that_stays_asks_after_the_last_try_and_try_again_gives_new_tries(self):
        self.git.move_base({'base.txt': 'x\n'})
        self.refuse_pushes()
        self.go(2)
        self.is_open()
        self.assertIsNone(self.step())  # the last try
        why, q = self.epic_ask()
        self.assertEqual((why, len(self.epics), self.problems()), ('epic-publish', 0, ['sync']))
        retry.problem(self.flow, publishretry.STEP, EPIC, 'request', 'it did not end')
        self.hook.unlink()
        self.epic_results = [self.server_error]
        self.answer(q, TRY_AGAIN)
        self.go(2)  # the answer, then the push of the base merge
        self.assertEqual((self.git.remote_head(), len(self.epics)), (self.git.head(), 1))
        self.assertEqual(self.problems(), ['request'])  # the push says nothing about the request
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.merge_commits(), 1)

    def test_a_server_error_of_the_read_of_the_base_waits_for_a_new_try(self):
        with mock.patch.object(remotes, 'remote_read',
                               return_value=(None, f'remote: {self.SERVER}\nfatal: it ended')):
            self.go(1)
        self.is_open()
        self.assertEqual((self.epics, self.problems()), ([], []))
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())


class Dirty(GateCase):
    """Files that are not committed in the epic worktree hold the base merge and the publish."""

    def dirty(self, name='notes.txt'):
        path = self.git.worktree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('not committed\n', encoding='utf-8')
        return path

    def worktree_problems(self, state='open'):
        return [note for note in retry.problems(self.flow).values()
                if (note['class'], note['state']) == ('worktree', state)]

    def test_a_clean_worktree_has_the_base_merge_all_stories_and_no_question(self):
        path = self.dirty()
        self.git.move_base({'base.txt': 'x\n'})
        head = self.git.head()
        self.go(4)  # the delay of the second look did not pass: one try
        self.is_open()  # no question
        self.assertEqual((len(self.epics), self.merge_commits(), self.git.head()), (0, 0, head))
        self.assertEqual(self.record()['epic']['dirty'],
                         {'files': ['notes.txt'], 'stage': 'base'})
        self.assertEqual(len(self.notes(epicdirty.WAITING)), 1)
        self.assertEqual(path.read_text(encoding='utf-8'), 'not committed\n')
        path.unlink()
        self.assertIsNone(self.step())  # the base merge and the publish: a new head
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual((len(self.epics), self.merge_commits()), (1, 1))
        for sid in ('1', '2', '3'):
            self.assertIn(f'| {sid} |', self.epics[0])
        self.assertNotIn('dirty', self.record()['epic'])
        self.assertEqual(self.open_questions(), [])

    def test_an_open_merge_with_no_fix_attempt_is_no_dirty_worktree(self):
        self.git.move_base({'README.md': 'base text\n'})
        self.git.work({'README.md': 'epic text\n'})
        epicsync.sync(self.flow, flows.load_flow(self.flow))  # a kill before the first attempt
        self.assertIsNone(self.step())
        self.assertEqual(len(self.decisions(MERGE)), 1)
        self.assertNotIn('dirty', self.record().get('epic') or {})

    def merged_are(self, sha):
        """The merge commit of each story."""
        with flows.edit_flow(self.flow) as info:
            for story in info['steps'].values():
                story['merged_sha'] = sha

    def test_a_restart_keeps_the_count_and_try_again_gives_new_tries(self):
        autopilot_fence.limits(self, worktree_retries=1, worktree_retry_delay='0s')
        self.merged_are('not-pushed')  # the remote does not have it: no request opens
        path = self.dirty()
        self.assertIsNone(self.step())
        self.is_open()
        self.restart()
        self.assertIsNone(self.step())  # the last try
        why, q = self.epic_ask()
        self.assertEqual(why, 'epic-publish')
        self.assertNotIn('notes.txt', q['question'])  # ids and fixed words only
        [problem] = self.worktree_problems()
        self.assertEqual((problem['names'], problem['count']), (['notes.txt'], 2))
        self.answer(q, TRY_AGAIN)
        self.go(2)  # the answer, then the first look: the files are there, and the tries start again
        self.assertEqual(self.open_questions(), [])
        self.assertIsNone(self.step())
        self.assertEqual(self.epic_ask()[0], 'epic-publish')
        self.assertEqual(len(self.epics), 0)
        path.unlink()
        self.merged_are('merged-1')  # the fake publish has the merge of each story
        self.answer(self.open_questions()[0], TRY_AGAIN)
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.worktree_problems(), [])
        self.assertEqual(len(self.worktree_problems('solved')), 1)

    def test_a_backlog_file_that_gets_dirty_soon_after_a_sync_stops_the_publish(self):
        def server_error():
            raise flows.FlowError('HTTP 502: Bad Gateway')
        autopilot_fence.limits(self, publish_retry_delay='0s')
        self.epic_results = [server_error]
        with mock.patch.object(ciwait, 'POLL_S', 3600):  # no new sync in the next passes
            self.assertIsNone(self.step())  # the sync, and a publish that needs a new try
            self.assertEqual(len(self.epics), 1)
            head = self.git.head()
            self.dirty('docs/backlog/20261224-item.md')
            self.go(3)
        self.assertEqual((len(self.epics), self.git.head(), self.git.remote_head()),
                         (1, head, head))
        self.assertEqual(self.record()['epic']['dirty']['files'],
                         ['docs/backlog/20261224-item.md'])
        self.is_open()

    def test_a_git_status_that_fails_is_no_clean_worktree(self):
        index = Path(autopilot_epicgit.git(self.git.worktree, 'rev-parse',
                                           '--path-format=absolute', '--git-path', 'index'))
        good, head = index.read_bytes(), self.git.head()
        self.git.move_base({'base.txt': 'x\n'})
        index.write_bytes(b'no index')  # `git status` exits 128
        self.go(2)
        self.assertEqual((self.epics, self.git.head()), ([], head))
        self.assertEqual(self.record()['epic']['dirty'],
                         {'files': [], 'stage': 'base', 'unread': True})
        self.is_open()
        index.write_bytes(good)
        self.head_checks(run_check('SUCCESS'))
        self.assertIsNone(self.step())  # the base merge and the publish: a new head
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())

    def test_a_file_that_gets_dirty_after_the_look_holds_the_base_merge_with_no_question(self):
        self.git.move_base({'base.txt': 'x\n'})
        head = self.git.head()
        self.dirty()
        with mock.patch.object(epicdirty, 'look', return_value=None):
            self.go(3)
        self.assertEqual((self.epics, self.git.head()), ([], head))
        self.is_open()


class Requests:
    """The requests of the fake `gh` and `glab`: list, create, view of `prhost` and ready."""
    GH, GL = 'https://github.com/o/r/pull/', 'https://gitlab.com/o/r/-/merge_requests/'

    def __init__(self, head=lambda: None):
        self.head = head  # the commit of the epic branch on the remote: the head of each request
        self.rows, self.creates, self.refusals = [], [], []
        self.lost = []  # the output of each create that opens its request and gives no URL
        self.no_drafts = None  # the output of each create of a draft
        self.ready_refusals, self.text_refusals = [], []
        self.view_errors = []  # the output of each read of one request that fails
        self.list_errors = []  # the same for each read of the list; '' for one that works

    def add(self, url, draft=False, state='open'):
        self.rows.append({'url': url, 'draft': draft, 'state': state, 'base': None, 'body': ''})

    def shown(self, row, github):
        if github:
            return {'url': row['url'], 'state': row['state'].upper(), 'baseRefName': row['base'],
                    'isDraft': row['draft'], 'headRefOid': row.get('head') or self.head(),
                    'isCrossRepository': False, 'createdAt': row.get('created'),
                    'body': row['body']}
        return {'web_url': row['url'], 'state': {'open': 'opened'}.get(row['state'], row['state']),
                'target_branch': row['base'], 'draft': row['draft'],
                'sha': row.get('head') or self.head(), 'created_at': row.get('created'),
                'source_project_id': 1, 'target_project_id': 1}

    def of(self, word):
        return next(row for row in self.rows
                    if row['url'] == word or row['url'].rsplit('/', 1)[-1] == word)

    def run(self, argv):
        """(code, output), or None for a call that is not one of these."""
        github, verb = argv[0] == 'gh', argv[2]
        if verb == 'merge' or any('/merge' in word and 'merge_requests/' not in word
                                  or '/statuses/' in word for word in argv[1:3]):
            raise AssertionError(f'the driver never merges and sets no commit status: {argv}')
        if argv[1] == 'api' and 'PATCH' in argv:
            if self.text_refusals:
                return 1, self.text_refusals.pop(0)
            number = argv[argv.index('PATCH') + 1].rsplit('/', 1)[-1]
            self.of(number)['body'] = argv[-1][len('body='):]
            return 0, ''
        if argv[1] not in ('pr', 'mr'):
            return None
        if verb == 'list':
            error = self.list_errors.pop(0) if self.list_errors else ''
            if error:
                return 1, error
            return 0, json.dumps([self.shown(row, github) for row in self.rows
                                  if not row.get('unlisted')])
        if verb == 'view' and (not github or argv[-1].startswith(prhost.GH_FIELDS)):
            if self.view_errors:
                return 1, self.view_errors.pop(0)
            return 0, json.dumps(self.shown(self.of(argv[3]), github))
        if verb == 'create':
            draft = '--draft' in argv
            self.creates.append(draft)
            if self.refusals:
                return 1, self.refusals.pop(0)
            if draft and self.no_drafts:
                return 1, self.no_drafts
            url = f'{self.GH if github else self.GL}{99 + len(self.rows)}'
            self.add(url, draft)
            flag = '--base' if github else '--target-branch'
            self.rows[-1].update(base=argv[argv.index(flag) + 1],
                                 body=argv[argv.index('--body' if github else '--description') + 1])
            if not self.lost:
                return 0, url
            said = self.lost.pop(0)  # a text of a failed command, or (exit code, output)
            return said if isinstance(said, tuple) else (1, said)
        if verb in ('ready', 'update'):
            draft = '--undo' in argv or '--draft' in argv
            if self.ready_refusals:
                return 1, self.ready_refusals.pop(0)
            if draft and self.no_drafts:
                return 1, self.no_drafts
            self.of(argv[3])['draft'] = draft
            return 0, ''
        return None


class PushedCase(GateCase):
    """The host keeps its requests, and each story is merged into the pushed epic branch.
    test_autopilot_flow_end uses it too."""

    DESIGN = 'docs/designs/20261224-digest.md'

    def setUp(self):
        self.requests = Requests(lambda: self.git.remote_head())
        super().setUp()
        autopilot_fence.limits(self, worktree_retries=1, worktree_retry_delay='0s',
                               publish_retry_delay='0s')
        (self.git.worktree / self.DESIGN).parent.mkdir(parents=True)
        self.git.work({self.DESIGN: self.design('Pushed goal.')})
        with flows.edit_flow(self.flow) as info:
            info['epic']['pr'] = None
            info['design'] = {'path': self.DESIGN,
                              'file': str(self.git.worktree / self.DESIGN)}
        self.merged(self.git.head())

    @staticmethod
    def design(goal):
        return f'# Epic: Digest\n\n## Goal\n\n{goal}\n'

    def fake_run_quiet(self, argv, *args, **kwargs):
        if argv[0] in ('gh', 'glab') and self.tool:
            done = self.requests.run(argv)
            if done:
                return done
        return super().fake_run_quiet(argv, *args, **kwargs)

    def merged(self, sha, *ids):
        with flows.edit_flow(self.flow) as info:
            for sid in ids or ('1', '2', '3'):
                info['steps'][sid].update(merged_sha=sha, merged_at=1)

    def dirty(self, name='notes.txt', text='not committed\n'):
        path = self.git.worktree / name
        path.write_text(text, encoding='utf-8')
        return path

    def repo_state(self):
        """What the pushed path must not change: the commits and the files."""
        return (self.git.head(), self.git.remote_head(),
                autopilot_epicgit.git(self.git.worktree, 'status', '--porcelain'))

    def real_publish(self):
        for target, name, value in ((steps, 'publish_epic', REAL_PUBLISH),
                                    (steps, 'git_remote', mock.Mock(return_value=(
                                        'origin', 'https://github.com/o/r.git')))):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)


class Pushed(PushedCase):
    """The worktree stays dirty: the final request from the pushed commits (`epicdirty`)."""

    def worktree_problem(self):
        [found] = [note for note in retry.problems(self.flow).values()
                   if (note['class'], note['state']) == ('worktree', 'open')]
        return found

    def test_the_request_has_the_pushed_commits_only_and_the_worktree_stays(self):
        path = self.dirty()
        self.dirty(self.DESIGN, self.design('Local goal.'))
        common.write_json(backlog.record_path(self.flow), {'items': {
            'k': {'state': 'pending', 'file': 'docs/backlog/20261224-item.md'}}})
        before = self.repo_state()
        self.go(2)
        self.assertEqual(self.epic_ask()[0], 'epic-publish')
        [row] = self.requests.rows
        self.assertEqual((self.requests.creates, row['draft'], row['base']),
                         ([True], True, self.branch))
        self.assertIn(f'This request was opened from the pushed commit `{before[0]}` of '
                      f'`{autopilot_epicgit.BRANCH}`.', row['body'])
        self.assertIn('Pushed goal.', row['body'])
        self.assertNotIn('Local goal.', row['body'])
        self.assertEqual((self.repo_state(), path.read_text(encoding='utf-8'), self.epics),
                         (before, 'not committed\n', []))
        info = flows.load_flow(self.flow)
        self.assertEqual((info['epic']['pr'], info['epic']['published_all'],
                          info['epic']['published_waiting']), (row['url'], False, None))
        self.assertFalse(flowdone.epic_published(info))
        moved = self.DESIGN.replace('designs/', 'designs/completed/')
        self.assertEqual(self.worktree_problem()['names'], [
            self.DESIGN, 'notes.txt', 'backlog item that did not land: '
            'docs/backlog/20261224-item.md',
            f'design move that did not land: {self.DESIGN} to {moved}'])
        self.restart()
        self.go(2)
        self.assertEqual((len(self.open_questions()), len(self.requests.creates)), (1, 1))

    def test_a_remote_head_without_a_done_story_opens_no_request(self):
        only_local = self.git.work({'story2.txt': 'x\n'}, 'merge of story 2', push=False)
        self.merged(only_local, '2')
        with flows.edit_flow(self.flow) as info:
            del info['steps']['3']['merged_sha']
        self.dirty()
        before = self.repo_state()
        self.go(2)
        self.assertEqual(self.epic_ask()[0], 'epic-publish')
        self.assertEqual((self.requests.creates, self.repo_state()), ([], before))
        self.assertIsNone(flows.load_flow(self.flow)['epic']['pr'])
        self.assertIn('no final request is open', self.worktree_problem()['what'])
        [note] = self.notes('the conductor opened no epic pull request from the pushed commits')
        self.assertTrue(note['reason'].endswith('of these stories: 2, 3'), note['reason'])

    def test_an_earlier_full_publish_is_not_the_publish_of_the_last_state(self):
        url = f'{Requests.GH}99'
        self.requests.add(url)
        self.requests.rows[0]['base'] = self.branch
        with flows.edit_flow(self.flow) as info:
            info['epic'].update(pr=url, published_all=True, published_waiting=[],
                                published_at=common.now())
        prhost.remember(self.flow, autopilot_epicgit.BRANCH, self.branch, url)
        self.assertTrue(flowdone.epic_published(flows.load_flow(self.flow)))
        self.dirty()
        self.go(2)
        self.assertEqual((self.epic_ask()[0], self.requests.creates), ('epic-publish', []))
        self.assertFalse(flowdone.epic_published(flows.load_flow(self.flow)))

    def test_a_host_with_no_drafts_gets_a_normal_request(self):
        for host, output in (
                ('github', 'pull request create failed: GraphQL: Draft pull requests are not '
                           'supported in this repository. (createPullRequest)'),
                ('gitlab', 'unknown flag: --draft\n\nUsage:  glab mr create [flags]\n\n'
                           'Flags:\n  -h, --help   show help')):
            with self.subTest(host=host):
                self.requests.__init__()
                self.requests.no_drafts = output
                url = f'https://{host}.com/o/r.git'
                with mock.patch.object(conductpush, 'epic_remote',
                                       return_value=(self.tmp.name, 'origin', url)), \
                        mock.patch.object(prhost, 'pr_tool', return_value=(host, None)):
                    got = epicdirty.from_pushed(self.flow, flows.load_flow(self.flow))
                self.assertEqual((got.kind, self.requests.creates),
                                 (publishretry.DONE, [True, False]))
                self.assertFalse(self.requests.rows[0]['draft'])
                with flows.edit_flow(self.flow) as info:
                    info.pop('requests')

    def test_a_temporary_server_error_gets_a_new_try_of_the_publish(self):
        self.requests.refusals = ['HTTP 502: Bad Gateway']
        self.dirty()
        self.go(2)
        self.is_open()  # the publish waits: no question
        self.assertEqual(self.requests.creates, [True])
        self.assertIsNone(self.step())
        self.assertEqual((self.epic_ask()[0], self.requests.creates),
                         ('epic-publish', [True, True]))
        self.assertEqual(len(self.requests.rows), 1)

    def test_a_clean_worktree_after_try_again_reuses_the_request_and_marks_it_ready(self):
        path = self.dirty()
        with mock.patch.object(steps, 'publish_epic', REAL_PUBLISH), \
                mock.patch.object(steps, 'git_remote',
                                  return_value=('origin', 'https://github.com/o/r.git')):
            self.go(2)
            [row] = self.requests.rows
            self.assertTrue(row['draft'])
            path.unlink()
            self.answer(self.epic_ask()[1], TRY_AGAIN)
            self.go(2)  # the answer, then the normal publish
            self.assertEqual((self.requests.creates, row['draft']), ([True], False))
            info = flows.load_flow(self.flow)
            self.assertEqual((info['epic']['pr'], info['epic']['published_all']), (row['url'], True))
            self.assertIn('/completed/', info['design']['path'])
            self.assertEqual(self.git.remote_head(), self.git.head())
            self.head_checks(run_check('SUCCESS'))
            self.is_done(self.settle())

    def publish_the_draft(self, *refusals):
        """The draft of the pushed commits, then a clean worktree and `Try again`; `gh pr ready`
        fails with refusals. The row of the request."""
        path = self.dirty()
        self.go(2)
        self.requests.ready_refusals = list(refusals)
        path.unlink()
        self.answer(self.epic_ask()[1], TRY_AGAIN)
        self.go(2)
        return self.requests.rows[0]

    def test_a_draft_that_is_not_ready_after_a_server_error_gets_a_new_try(self):
        self.real_publish()
        row = self.publish_the_draft('HTTP 502: Bad Gateway')
        self.assertEqual((row['draft'], flowdone.epic_published(flows.load_flow(self.flow)),
                          self.open_questions()), (True, False, []))
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertFalse(row['draft'])

    def test_a_request_that_stays_a_draft_asks_and_the_flow_is_not_done(self):
        self.real_publish()
        row = self.publish_the_draft('permission denied')
        self.head_checks(run_check('SUCCESS'))
        self.go(3)
        self.assertEqual((self.epic_ask()[0], row['draft'], flows.load_flow(self.flow)['state']),
                         ('epic-publish', True, 'active'))

    def test_a_closed_request_asks_the_owner_one_time(self):
        url = f'{Requests.GH}99'
        self.requests.add(url, state='closed')
        self.requests.rows[0]['base'] = self.branch
        prhost.remember(self.flow, autopilot_epicgit.BRANCH, self.branch, url)
        self.dirty()
        self.go(2)
        why, q = self.epic_ask()
        self.assertEqual((why, self.requests.creates), ('epic-user', []))
        questions.cancel(self.flow, 'the queue was cleared', qid=q['qid'])
        self.go(2)  # no reply: no second question, and the flow ends with no request
        info = flows.load_flow(self.flow)
        self.assertEqual((info['state'], info['result'], self.requests.creates),
                         ('done', 'incomplete', []))

    def test_a_kill_between_the_request_and_its_record_opens_one_request(self):
        self.dirty()
        with mock.patch.object(prhost, 'remember', side_effect=end_tests.Killed('remember')), \
                self.assertRaises(end_tests.Killed):
            self.go(2)
        self.restart()
        self.go(2)
        [row] = self.requests.rows
        self.assertEqual((self.requests.creates, flows.load_flow(self.flow)['epic']['pr']),
                         ([True], row['url']))

    def test_a_create_that_a_killed_command_left_gets_no_second_one(self):
        self.real_publish()
        self.head_checks(run_check('SUCCESS'))
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        folder = journal.ops_dir(flow=self.flow)
        with journal.op_lock(folder, prhost.FINAL_KIND):
            journal.begin(folder, prhost.FINAL_KIND).watched(
                lambda: common.child_started('pr-create', child.pid))
        with mock.patch.object(journal, 'ORPHAN_WAIT_S', 0):
            self.go(3)
        why, q = self.epic_ask()
        self.assertEqual((why, self.requests.creates), ('epic-publish', []))
        self.assertIn('pr-create', (common.flow_dir(self.flow) / 'decisions.jsonl')
                      .read_text(encoding='utf-8'))
        child.kill()
        child.wait()
        self.answer(q, TRY_AGAIN)
        self.go(3)
        [row] = self.requests.rows
        self.assertEqual((self.requests.creates, flows.load_flow(self.flow)['epic']['pr']),
                         ([False], row['url']))

    def test_a_file_that_gets_dirty_before_the_publish_is_not_committed(self):
        self.real_publish()
        before = (self.git.head(), self.git.remote_head())
        body = conductpr.body

        def late(*args):  # after the look of the gate, before the publish takes the lock
            path = self.git.worktree / 'docs/backlog/20261224-item.md'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('of the user\n', encoding='utf-8')
            return body(*args)

        with mock.patch.object(conductpr, 'body', late):
            self.assertIsNone(self.step())
        self.assertEqual(((self.git.head(), self.git.remote_head()), self.requests.creates),
                         (before, []))
        self.is_open()  # no question: the next pass waits for a clean worktree
        self.assertIsNone(self.step())
        self.assertEqual(self.record()['epic']['dirty']['files'],
                         ['docs/backlog/20261224-item.md'])

    def test_a_force_push_before_the_fetch_opens_no_request(self):
        fetch = remotes.fetch_pushed

        def forced(*args):
            autopilot_epicgit.git(self.git.worktree, 'push', '-q', '-f', 'origin',
                                  f'HEAD~1:refs/heads/{autopilot_epicgit.BRANCH}')
            return fetch(*args)

        self.dirty()
        with mock.patch.object(remotes, 'fetch_pushed', forced):
            self.go(2)
        self.assertEqual((self.epic_ask()[0], self.requests.creates), ('epic-publish', []))

    def test_a_held_flow_opens_no_request_from_the_pushed_commits(self):
        for state in flows.HELD_STATES:
            with self.subTest(state=state):
                with flows.edit_flow(self.flow) as info:
                    info['state'] = state
                got = epicdirty.from_pushed(self.flow, flows.load_flow(self.flow))
                self.assertEqual((got.kind, self.requests.creates), (publishretry.WAIT, []))


class Stopped(PushedCase):
    """A kill between a publish write and its commit: the gate finishes the publish
    (`publishwrites`) with no question."""

    ITEMS = {'one': 'docs/backlog/20261224-one.md', 'two': 'docs/backlog/20261224-two.md'}

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, worktree_retries=1, worktree_retry_delay='1h',
                               publish_retry_delay='0s')
        self.real_publish()
        common.write_json(backlog.record_path(self.flow), {'items': {
            key: {'file': name, 'title': key, 'worth': 'yes', 'priority': 'P2', 'step': None,
                  'state': 'pending', 'text': f'---\nfinding_key: {key}\n---\n# {key}\n'}
            for key, name in self.ITEMS.items()}})
        self.head_checks(run_check(status='IN_PROGRESS'))

    def stop_at(self, point):
        def crash(name):
            if name == point:
                raise end_tests.Killed(name)

        with mock.patch.object(common, 'crash_point', crash), \
                self.assertRaises(end_tests.Killed):
            self.go(2)
        self.restart()

    def writes(self):
        return publishwrites.saved(flows.load_flow(self.flow))

    def in_git(self, *argv):
        return autopilot_epicgit.git(self.git.worktree, *argv)

    def committed(self):
        return self.in_git('ls-tree', '-r', '--name-only', 'HEAD').splitlines()

    def assert_published(self):
        self.assertIsNone(self.step())  # the finish, then the publish
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        readme = self.in_git('show', 'HEAD:docs/backlog/README.md')
        for name in self.ITEMS.values():
            self.assertIn(name, self.committed())
            self.assertIn(Path(name).name, readme)
        self.assertEqual({e['state'] for e in backlog.load_record(self.flow)['items'].values()},
                         {'merged'})
        self.assertEqual((self.in_git('status', '--porcelain'), self.git.remote_head()),
                         ('', self.git.head()))
        self.assertEqual((self.writes(), self.open_questions()), (None, []))

    def test_a_stop_after_the_first_backlog_file(self):
        self.stop_at('design-publish.writing')
        self.assertEqual([(self.git.worktree / name).is_file() for name in self.ITEMS.values()],
                         [True, False])
        temp = Path(self.writes()['temps'][0])  # of the file that the recovery does not write
        temp.write_bytes(b'a part')
        self.assert_published()
        self.assertEqual((temp.exists(), self.notes(epicdirty.WAITING)), (False, []))

    def test_a_stop_before_the_commit_of_the_backlog(self):
        self.stop_at('design-publish.landed')
        self.assertNotIn(self.ITEMS['one'], self.committed())
        self.assert_published()
        self.assertEqual(self.notes(epicdirty.WAITING), [])

    def test_a_stop_in_the_design_move(self):
        linking = self.git.worktree / 'docs/designs/README.md'
        linking.write_bytes(b'caf\xe9 [d](20261224-digest.md)\n')  # not UTF-8
        # Git on Windows writes CRLF (core.autocrlf) when it brings a file back: keep the bytes
        (self.git.worktree / '.gitattributes').write_bytes(b'docs/designs/README.md -text\n')
        self.in_git('add', '--', '.gitattributes', 'docs/designs/README.md')
        self.in_git('commit', '-qm', 'a link to the design')
        moved = self.DESIGN.replace('designs/', 'designs/completed/')
        self.stop_at('design-publish.moving')
        self.assertTrue(self.writes()['move'])
        self.assertTrue((self.git.worktree / moved).is_file())
        self.assert_published()
        self.assertEqual((moved in self.committed(), self.DESIGN in self.committed(),
                          self.notes(epicdirty.WAITING)), (True, False, []))
        self.assertEqual(linking.read_bytes(), b'caf\xe9 [d](completed/20261224-digest.md)\n')

    def snapshot(self):
        """The commit, the files and the record: what a held recovery must not change."""
        return (self.in_git('rev-parse', 'HEAD'),
                self.in_git('status', '--porcelain', '--untracked-files=all'), self.writes())

    def test_a_change_of_the_user_holds_a_stopped_design_move(self):
        self.git.work({'docs/designs/README.md': '[d](20261224-digest.md)\n'})
        self.stop_at('design-publish.moving')
        linking = self.git.worktree / 'docs/designs/README.md'
        moved = self.git.worktree / self.DESIGN.replace('designs/', 'designs/completed/')

        def held():
            before = self.snapshot(), linking.read_bytes(), moved.read_bytes()
            self.assertIsNone(self.step())
            self.assertEqual((self.snapshot(), linking.read_bytes(), moved.read_bytes()), before)

        for path in (linking, moved):
            written = path.read_bytes()
            path.write_bytes(written + b'of the user\n')
            held()
            path.write_bytes(written)
        written = linking.read_bytes()
        linking.write_bytes(written + b'staged\n')
        self.in_git('add', '--', 'docs/designs/README.md')
        linking.write_bytes(written)
        held()
        self.in_git('reset', '-q', '--', 'docs/designs/README.md')
        self.assert_published()

    def test_a_stop_after_the_commit_of_the_design_move(self):
        self.stop_at('design-publish.moved')
        self.assert_published()
        self.assertIn(self.DESIGN.replace('designs/', 'designs/completed/'), self.committed())

    def test_a_record_stays_after_its_commit_while_a_file_is_dirty(self):
        with mock.patch.object(publishwrites, 'clear', side_effect=end_tests.Killed('clear')), \
                self.assertRaises(end_tests.Killed):
            self.go(2)
        self.restart()
        path = self.git.worktree / self.ITEMS['one']
        committed, head = path.read_bytes(), self.git.head()
        path.write_bytes(committed + b'of the user\n')
        self.assertIsNone(self.step())
        self.assertEqual((self.git.head(), bool(self.writes())), (head, True))
        path.write_bytes(committed)
        self.assert_published()

    def test_a_commit_that_fails_in_the_recovery_is_tried_again(self):
        self.stop_at('design-publish.writing')
        with mock.patch.object(steps, 'commit_paths', side_effect=flows.FlowError('no commit')):
            self.assertIsNone(self.step())
        self.assertTrue(self.writes())
        self.assert_published()

    def test_a_readme_of_a_later_commit_gets_the_links_with_the_next_publish(self):
        self.stop_at('design-publish.writing')
        self.git.work({'docs/backlog/README.md': '# Backlog of the user\n'}, push=False)
        self.assert_published()
        self.assertIn('# Backlog of the user',
                      self.in_git('show', 'HEAD:docs/backlog/README.md'))

    def test_a_paused_flow_and_a_taken_over_flow_get_no_write(self):
        self.stop_at('design-publish.writing')
        before = self.snapshot()
        for name, value in (('state', 'paused'), ('taken_over', 'other-flow')):
            with self.subTest(name):
                with flows.edit_flow(self.flow) as info:
                    old = info.get(name)
                    info[name] = value
                epicdirty.finish_writes(self.flow, self.git.worktree)
                self.assertEqual(self.snapshot(), before)
                with flows.edit_flow(self.flow) as info:
                    info[name] = old

    def test_a_file_that_the_user_changed_holds_the_publish(self):
        self.stop_at('design-publish.writing')
        one, two = (self.git.worktree / name for name in self.ITEMS.values())
        written, head = one.read_bytes(), self.git.head()

        def held():
            self.assertIsNone(self.step())
            self.assertEqual((self.git.head(), two.exists(), bool(self.writes())),
                             (head, False, True))

        for changed in (written + b'of the user\n', written.replace(b'# one', b'#  one'),
                        written.rstrip()):
            one.write_bytes(changed)
            held()
        one.write_bytes(written + b'staged\n')
        self.in_git('add', '--', self.ITEMS['one'])
        one.write_bytes(written)
        held()
        with self.assertRaises(steps.HeldWorktree):  # `design publish` by hand too
            steps.publish_epic(self.flow)
        self.assertEqual((self.git.head(), two.exists()), (head, False))
        self.in_git('reset', '-q', '--', self.ITEMS['one'])
        self.assert_published()

    def test_a_temporary_file_that_the_record_does_not_name_stays(self):
        self.stop_at('design-publish.writing')
        name = 'docs/backlog/.20261224-two.md.1.2.tmp'
        (self.git.worktree / name).write_bytes(b'of another process')
        self.assertIsNone(self.step())
        self.assertEqual((self.git.worktree / name).read_bytes(), b'of another process')
        self.assertLessEqual(set(self.ITEMS.values()), set(self.committed()))
        self.assertEqual((self.writes(), self.record()['epic']['dirty']['files']), (None, [name]))

    def test_a_worktree_on_another_branch_gets_no_write_and_no_commit(self):
        self.stop_at('design-publish.writing')
        self.in_git('switch', '-q', '-c', 'other')
        before = self.snapshot()
        self.assertIsNone(self.step())
        with self.assertRaises(flows.FlowError):
            steps.publish_epic(self.flow)
        self.assertEqual(self.snapshot(), before)


class ProofCase(PushedCase):
    """The real publish and a passed check of the request: the owner can merge it on the host."""

    def setUp(self):
        super().setUp()
        self.real_publish()
        autopilot_fence.limits(self, worktree_retries=1, worktree_retry_delay='0s',
                               publish_retries=1, publish_retry_delay='0s')
        self.head_checks(run_check('SUCCESS'))

    def flow_proof(self):
        info = flows.load_flow(self.flow)
        return info['state'], info['epic'].get('proof')

    def is_proven(self):
        """The flow ends, with the proof of its one request."""
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        [row] = self.requests.rows
        proof = self.flow_proof()[1]
        self.assertEqual((proof['url'], proof['base'], proof['head'], sorted(proof['stories'])),
                         (row['url'], self.branch, self.git.remote_head(), ['1', '2', '3']))

    def merge_on_host(self):
        """The owner merges the open request while the gate waits, and the base moves: the gate
        would then merge the base into the epic branch, after the head of the request."""
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.assertIsNone(self.go(2))
        [row] = self.requests.rows
        row.update(state='merged', head=self.git.remote_head())
        autopilot_epicgit.git(self.repo, 'merge', '-q', '--no-ff', '-m', 'merge the request',
                              row['head'])
        self.git.move_base({'base.txt': 'x\n'})
        with conductrec.edit(self.flow) as rec:
            rec['epic']['synced'] = None  # the next pass reads the base again
        return row

    def untouched(self):
        """What a merged request must not change: the merges, the remote head and the creates."""
        return self.merge_commits(), self.git.remote_head(), len(self.requests.creates)

    def asks_for_parts(self):
        """One pass finds that the merged request lacks a part: one question, with no base merge
        and no new request. The question."""
        before = self.untouched()
        self.assertIsNone(self.step())
        why, q = self.epic_ask()
        self.assertEqual((why, self.flow_proof()), ('epic-user', ('active', {})))
        self.assertIn('lacks a part', q['question'])
        self.assertEqual(q['context']['happened'], qcontext.EPIC[conductasks.MERGED_PARTS].happened)
        self.assertIsNone(self.step())  # it waits for the answer
        self.assertEqual((self.untouched(), len(self.open_questions())), (before, 1))
        return q

    def open_problem(self):
        [found] = [row for row in retry.problems(self.flow).values() if row['state'] == retry.OPEN]
        return found


class Proof(ProofCase):
    """The flow is done only with a proof of the final request (`prhost.proof`)."""

    def test_a_kill_between_the_request_and_its_proof_does_not_end_the_flow(self):
        def point(name):
            if name == 'design-publish.recorded':
                raise end_tests.Killed(name)

        with mock.patch.object(common, 'crash_point', point), \
                self.assertRaises(end_tests.Killed):
            self.go(3)
        info = flows.load_flow(self.flow)
        [row] = self.requests.rows
        self.assertEqual((info['epic']['pr'], self.flow_proof(), flowdone.epic_published(info)),
                         (row['url'], ('active', {}), False))
        self.restart()
        self.is_proven()
        self.assertEqual(len(self.requests.creates), 1)

    def test_a_push_from_the_epic_worktree_before_the_proof_read_asks_nothing(self):
        real, pushed = epicready.prove, []

        def prove(info, url, sha):
            if not pushed:  # after the checks of `sha`
                pushed.append(self.git.work({'user.txt': 'x\n'}))
            return real(info, url, sha)

        self.head_checks(run_check(status='IN_PROGRESS'))
        self.assertIsNone(self.go(2))
        self.head_checks(run_check('SUCCESS'))
        with mock.patch.object(epicready, 'prove', prove):
            self.assertIsNone(self.go(1))
        self.assertEqual((len(pushed), self.open_questions(), self.flow_proof()[0]),
                         (1, [], 'active'))
        self.assertEqual([row for row in retry.problems(self.flow).values()
                          if row['state'] == retry.OPEN], [])
        self.head_checks(run_check('SUCCESS'))
        self.assertIsNone(self.go(1))  # the checks of the new head
        self.is_proven()

    def test_a_repeated_publish_and_a_repeated_pass_use_the_same_request(self):
        self.head_checks(run_check(status='IN_PROGRESS'))  # the gate waits, the flow stays open
        self.assertIsNone(self.go(2))
        [row] = self.requests.rows
        with flows.edit_flow(self.flow) as info:
            info['epic']['proof'] = {}  # as a kill leaves it: the next pass publishes again
        self.restart()
        self.head_checks(run_check(status='IN_PROGRESS'))  # the publish moved the design
        with mock.patch.object(steps, 'publish_epic', wraps=REAL_PUBLISH) as published:
            self.assertIsNone(self.go(2))
        self.assertEqual(published.call_count, 1)
        first, again = steps.publish_epic(self.flow), steps.publish_epic(self.flow)  # by hand
        self.assertEqual((first['pr']['url'], again['pr']['url'], again['flow_done']),
                         (row['url'], row['url'], False))
        self.restart()
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.go(2)['conductor'], 'quiet')  # a pass after the end
        self.assertEqual((self.requests.rows, len(self.requests.creates)), ([row], 1))
        state, proof = self.flow_proof()
        self.assertEqual((state, proof['url'], proof['head'], sorted(proof['stories'])),
                         ('done', row['url'], self.git.remote_head(), ['1', '2', '3']))

    def test_an_older_head_waits_and_the_next_read_gives_the_proof(self):
        self.requests.head = lambda: autopilot_epicgit.git(self.git.worktree, 'rev-parse',
                                                           'HEAD~1')
        self.assertIsNone(self.step())
        self.assertEqual((self.flow_proof(), self.open_questions()), (('active', {}), []))
        self.requests.head = self.git.remote_head
        self.is_proven()

    def test_a_request_merged_before_a_base_merge_of_the_gate_still_ends_the_flow(self):
        row = self.merge_on_host()
        before = self.untouched()
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        self.is_done(self.step())  # one pass, with no base merge
        self.assertEqual((self.untouched(), self.flow_proof()[1]['head'],
                          self.notes(conductepic.BASE_MERGED)), (before, row['head'], []))

    def test_a_merged_request_without_a_later_commit_asks_and_does_not_wait(self):
        self.merge_on_host()
        self.git.work({'late.txt': 'x\n'})  # no merge: the request does not have this work
        self.asks_after_the_host_merge()

    def test_a_merge_of_other_work_after_the_merged_request_is_no_proof(self):
        self.merge_on_host()
        wt = self.git.worktree
        autopilot_epicgit.git(wt, 'checkout', '-q', '-b', 'late')
        self.git.work({'late.txt': 'x\n'})
        autopilot_epicgit.git(wt, 'checkout', '-q', '-')
        autopilot_epicgit.git(wt, 'merge', '-q', '--no-ff', '-m', 'merge late', 'late')
        self.asks_after_the_host_merge()

    def test_a_change_in_a_base_merge_after_the_merged_request_is_no_proof(self):
        self.merge_on_host()
        wt = self.git.worktree
        autopilot_epicgit.git(wt, 'merge', '-q', '--no-ff', '--no-commit', self.branch)
        (wt / 'late.txt').write_text('x\n', encoding='utf-8')  # only the merge commit has it
        autopilot_epicgit.git(wt, 'add', '--', 'late.txt')
        autopilot_epicgit.git(wt, 'commit', '-qm', 'merge the base')
        autopilot_epicgit.git(wt, 'push', '-q', 'origin', autopilot_epicgit.BRANCH)
        self.asks_after_the_host_merge()

    def asks_after_the_host_merge(self):
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        self.assertIn(mergedrequest.LATER_WORK, self.asks_for_parts()['question'])

    def asks_about_the_proof(self):
        """Passes until the question about the proof comes; the question and the tries."""
        for _ in range(5):
            if self.open_questions():
                break
            self.assertIsNone(self.step())
        why, q = self.epic_ask()
        self.assertEqual((why, self.flow_proof()), ('epic-user', ('active', {})))
        self.assertIn('cannot prove', q['question'])
        [found] = [row for row in retry.problems(self.flow).values() if row['state'] == retry.OPEN]
        return q, len(found['tries'])

    def test_a_failed_read_of_the_proof_counts_each_retry_and_asks(self):
        read = prhost.read_host

        def unread(folder, what, argv, kind):  # the read of the proof only
            if what.startswith('request '):
                raise prhost.PrLookupError(f'{prhost.LOOKUP_FAILED}: HTTP 502: Bad Gateway')
            return read(folder, what, argv, kind)

        with mock.patch.object(prhost, 'read_host', unread):
            q, tries = self.asks_about_the_proof()
        self.assertEqual(tries, 2)
        self.answer(q, TRY_AGAIN)
        self.is_proven()

    def test_a_wrong_proof_asks_with_no_new_try(self):
        self.requests.head = lambda: 'f' * 40
        q, tries = self.asks_about_the_proof()
        self.assertEqual(tries, 1)
        self.requests.head = self.git.remote_head
        self.answer(q, TRY_AGAIN)
        self.is_proven()

    def test_the_gate_reads_the_proof_again_before_the_end(self):
        self.head_checks()
        self.assertIsNone(self.go(2))
        [row] = self.requests.rows
        self.assertEqual(self.flow_proof()[1]['head'], self.git.remote_head())
        self.requests.view_errors.append('HTTP 502: Bad Gateway')  # a failed read waits
        self.head_checks(run_check('SUCCESS'))
        self.assertIsNone(self.step())
        self.assertEqual((self.flow_proof()[0], self.open_questions()), ('active', []))
        row['base'] = 'release'  # retargeted on the host
        self.assertIsNone(self.go(2))
        why, q = self.epic_ask()
        self.assertEqual((why, self.flow_proof()[0]), ('epic-user', 'active'))
        self.assertIn('cannot prove', q['question'])
        row['base'] = self.branch
        self.answer(q, TRY_AGAIN)
        self.is_proven()

    def unread_at_the_end(self):
        """A published request, then checks that pass and a proof read that fails: the reads."""
        self.head_checks()
        self.assertIsNone(self.go(2))
        read, reads = prhost.read_host, []

        def unread(folder, what, argv, kind):  # the read of the proof only
            if what.startswith('request '):
                reads.append(what)
                raise prhost.PrLookupError(f'{prhost.LOOKUP_FAILED}: HTTP 502: Bad Gateway')
            return read(folder, what, argv, kind)

        patcher = mock.patch.object(prhost, 'read_host', unread)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.head_checks(run_check('SUCCESS'))
        return patcher, reads

    def test_a_failed_read_at_the_end_waits_for_the_delay_of_a_new_try(self):
        autopilot_fence.limits(self, publish_retry_delay='1h')
        _, reads = self.unread_at_the_end()
        for _ in range(3):
            self.assertIsNone(self.step())
        self.assertEqual((len(reads), self.flow_proof()[0], self.open_questions()),
                         (1, 'active', []))

    def test_the_wait_for_a_new_proof_read_reads_no_remote_in_each_pass(self):
        autopilot_fence.limits(self, publish_retry_delay='1h')
        _, reads = self.unread_at_the_end()
        for _ in range(5):
            self.assertIsNone(self.step())
            if reads:
                break
        self.assertEqual(len(reads), 1)
        with mock.patch.object(ciwait, 'POLL_S', 3600), \
                mock.patch.object(epicstory, 'ahead', wraps=epicstory.ahead) as ahead:
            self.go(3)
        ahead.assert_not_called()
        self.assertEqual((len(reads), self.flow_proof()[0], self.open_questions()),
                         (1, 'active', []))

    def test_a_failed_read_at_the_end_asks_after_the_last_try(self):
        patcher, reads = self.unread_at_the_end()
        for _ in range(5):
            if self.open_questions():
                break
            self.assertIsNone(self.step())
        why, q = self.epic_ask()
        self.assertEqual((why, len(reads), self.flow_proof()[0]), ('epic-user', 2, 'active'))
        self.assertIn('cannot prove', q['question'])
        self.assertEqual(q['context']['happened'], qcontext.EPIC[conductasks.UNPROVED].happened)
        self.assertTrue(q['context']['error'])
        patcher.stop()
        self.answer(q, TRY_AGAIN)
        self.is_proven()

    def test_an_epic_with_no_request_tool_is_not_complete(self):
        why = 'pushed only: install and log in to gh to open the pull request'
        with mock.patch.object(prhost, 'pr_tool', return_value=('github', why)):
            self.go(2)
            self.assertEqual(self.record()['epic']['ask']['why'], 'epic-no-pr')
            [q] = self.open_questions()
            self.answer(q, conductasks.FINISH)
            self.is_done(self.settle())
        info = flows.load_flow(self.flow)
        self.assertEqual((info['result'], self.requests.creates), ('incomplete', []))
        facts = reportfacts.facts(self.flow, info)
        [found] = [row for row in facts['problems']
                   if row['state'] == retry.OPEN and row['class'] != 'cleanup']
        self.assertIn('install and log in to gh', found['what'])
        self.assertIn(f'AP design publish --flow {self.flow}', found['action'])
        self.assertIn(found['action'], facts['owner_actions'])


class MergedRequest(ProofCase):
    """A final request that the owner merged while a publish or a base sync was due."""

    def test_a_base_merge_pushed_after_the_merged_head_still_ends_the_flow(self):
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.assertIsNone(self.go(2))
        [row] = self.requests.rows
        merged_head = row['head'] = self.git.remote_head()  # the host shows this head
        self.git.move_base({'base.txt': 'x\n'})
        with conductrec.edit(self.flow) as rec:
            rec['epic']['synced'] = None
        self.assertIsNone(self.step())  # the gate merges the base while the request is open
        self.assertNotEqual(self.git.remote_head(), merged_head)
        row['state'] = 'merged'
        autopilot_epicgit.git(self.repo, 'merge', '-q', '--no-ff', '-m', 'merge the request',
                              merged_head)
        autopilot_epicgit.git(self.repo, 'push', '-q', 'origin', self.branch)
        with conductrec.edit(self.flow) as rec:
            rec['epic']['synced'] = None
        before = self.untouched()
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        self.is_done(self.step())
        self.assertEqual((self.untouched(), self.flow_proof()[1]['head']), (before, merged_head))

    def test_a_merged_head_after_the_local_branch_and_a_removed_item_are_complete(self):
        row = self.merge_on_host()
        clone = Path(self.tmp.name) / 'host-clone'
        autopilot_epicgit.git(self.repo, 'clone', '-q', '-b', autopilot_epicgit.BRANCH,
                              str(self.git.remote), str(clone))

        def on_host(*argv):
            return autopilot_epicgit.git(clone, '-c', 'user.name=t',
                                         '-c', 'user.email=t@example.org', *argv)

        (clone / 'docs' / 'backlog').mkdir(parents=True, exist_ok=True)
        (clone / 'docs' / 'backlog' / 'gone.md').write_text('x\n', encoding='utf-8')
        on_host('add', '--', 'docs/backlog/gone.md')
        on_host('commit', '-qm', 'an item')
        on_host('rm', '-q', '--', 'docs/backlog/gone.md')
        on_host('commit', '-qm', 'the item is solved')
        row['head'] = on_host('rev-parse', 'HEAD')  # only the host has this head
        number = row['url'].rsplit('/', 1)[-1]
        on_host('push', '-q', 'origin', f'HEAD:refs/pull/{number}/head')
        common.write_json(backlog.record_path(self.flow), {'items': {
            'k': {'state': 'merged', 'file': 'docs/backlog/gone.md'}}})
        self.head_checks(run_check('SUCCESS'), state='MERGED', head=row['head'])
        self.is_done(self.step())
        self.assertEqual(self.flow_proof()[1]['head'], row['head'])

    def test_a_merged_request_that_lacks_parts_asks_one_question_and_changes_nothing(self):
        row = self.merge_on_host()
        item, old = 'docs/backlog/20261224-item.md', self.DESIGN
        row.update(head=flows.load_flow(self.flow)['steps']['1']['merged_sha'],  # before the move
                   base='release')
        self.merged(self.git.work({'late.txt': 'x\n'}), '3')
        common.write_json(backlog.record_path(self.flow), {'items': {
            'k': {'state': 'pending', 'file': item}}})
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        q = self.asks_for_parts()
        for word in (mergedrequest.OTHER_BASE, 'the merge of these stories: 3',
                     '1 backlog item(s)', mergedrequest.DESIGN_MOVE):
            self.assertIn(word, q['question'])
        self.assertNotIn('docs/backlog', q['question'])  # ids, counts and fixed words only
        found = self.open_problem()
        self.assertEqual(found['names'],
                         [item, old, old.replace('designs/', 'designs/completed/')])
        self.assertIn(f'AP design publish --flow {self.flow}', found['action'])
        for text in (found['action'], q['question']):  # the gate also finds a merged new request
            self.assertNotIn('do not merge', text.lower())

    def test_a_merged_head_that_deleted_the_design_lacks_the_design_move(self):
        row = self.merge_on_host()
        wt = self.git.worktree
        autopilot_epicgit.git(wt, 'rm', '-q', '--',
                              self.DESIGN.replace('designs/', 'designs/completed/'))
        autopilot_epicgit.git(wt, 'commit', '-qm', 'drop the design')
        autopilot_epicgit.git(wt, 'push', '-q', 'origin', autopilot_epicgit.BRANCH)
        row['head'] = self.git.head()
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        question = self.asks_for_parts()['question']
        self.assertIn(mergedrequest.DESIGN_MOVE, question)
        self.assertNotIn('stories', question)

    def test_try_again_after_a_new_request_of_the_owner_ends_the_flow_with_it(self):
        self.merge_on_host()
        self.merged(self.git.work({'late.txt': 'x\n'}), '3')
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        q = self.asks_for_parts()
        by_hand = steps.publish_epic(self.flow)  # it pushes, and it opens no new request
        self.assertEqual((by_hand['pr'], len(self.requests.creates)), (None, 1))
        url = f'{Requests.GH}200'
        self.requests.add(url)
        self.requests.rows[-1]['base'] = self.branch
        self.answer(q, TRY_AGAIN)
        self.head_checks(run_check('SUCCESS'))
        self.go(2)  # the answer, then the base merge and the publish with the new request
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual((self.flow_proof()[1]['url'], len(self.requests.creates)), (url, 1))

    def opened(self, age):
        """The time of the host, age minutes after the start of the flow."""
        return time.strftime('%Y-%m-%dT%H:%M:%SZ',
                             time.gmtime(flows.load_flow(self.flow)['created'] + 60 * age))

    def request(self, number, age, **fields):
        """One more merged request of the epic branch on the host (age: see `opened`); its row."""
        self.requests.add(f'{Requests.GH}{number}', state='merged')
        row = self.requests.rows[-1]
        row.update({'base': self.branch, 'created': self.opened(age), **fields})
        return row

    def lacks_a_story(self):
        """The recorded request merged before the last work of story 3. (Its row, its head.)"""
        row = self.merge_on_host()
        old = row['head']
        row['created'] = self.opened(10)
        self.merged(self.git.work({'late.txt': 'x\n'}), '3')
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        return row, old

    def recorded(self):
        info = flows.load_flow(self.flow)
        return info['requests'][autopilot_epicgit.BRANCH]['url']

    def test_a_new_request_that_the_owner_merged_before_try_again_ends_the_flow(self):
        self.lacks_a_story()
        q = self.asks_for_parts()
        new = self.request(200, 20, head=self.git.remote_head())
        autopilot_epicgit.git(self.repo, 'merge', '-q', '--no-ff', '-m', 'merge the new request',
                              new['head'])
        autopilot_epicgit.git(self.repo, 'push', '-q', 'origin', self.branch)
        before = self.untouched()
        self.answer(q, TRY_AGAIN)
        self.is_done(self.settle())
        info = flows.load_flow(self.flow)
        proof = self.flow_proof()[1]
        self.assertEqual((proof['url'], proof['head'], sorted(proof['stories'])),
                         (new['url'], new['head'], ['1', '2', '3']))
        self.assertEqual((self.recorded(), info['epic']['pr'], info['result'], self.untouched()),
                         (new['url'], new['url'], 'complete', before))
        self.assertEqual([row for row in retry.problems(self.flow).values()
                          if row['state'] == retry.OPEN], [])

    def test_only_a_newer_merged_request_into_the_base_takes_the_place_of_the_recorded_one(self):
        row, _ = self.lacks_a_story()
        whole = self.git.remote_head()
        rows = self.requests.rows
        for name, more, wanted in (
                ('another base', [(200, 20, {'base': 'release'})], None),
                ('older than the recorded one', [(8, 5, {})], None),
                ('closed', [(200, 20, {'state': 'closed'})], None),
                ('of the same second', [(200, 10, {})], 200),
                ('the newest one', [(201, 30, {}), (200, 20, {'head': row['head']})], 201)):
            with self.subTest(name):
                del rows[1:]
                for number, age, fields in more:
                    self.request(number, age, **{'head': whole, **fields})
                found = mergedrequest.look(self.flow, flows.load_flow(self.flow))
                self.assertEqual((found.url, not found.parts), (
                    f'{Requests.GH}{wanted}' if wanted else row['url'], bool(wanted)))
        row['unlisted'] = True  # the start of the flow is the limit then
        for age, wanted in ((-5, row['url']), (0, f'{Requests.GH}200'), (5, f'{Requests.GH}200')):
            with self.subTest('the recorded one is not in the list', age=age):
                del rows[1:]
                self.request(200, age, head=whole)
                self.assertEqual(mergedrequest.look(self.flow, flows.load_flow(self.flow)).url,
                                 wanted)
        with flows.edit_flow(self.flow) as info:
            del info['created']  # no limit is known then: no request counts
        self.assertEqual(mergedrequest.look(self.flow, flows.load_flow(self.flow)).url, row['url'])

    def test_a_newer_merged_request_that_lacks_a_part_names_its_own_parts(self):
        row, old = self.lacks_a_story()
        row['head'] = flows.load_flow(self.flow)['steps']['1']['merged_sha']  # before the move
        q = self.asks_for_parts()
        self.assertIn(mergedrequest.DESIGN_MOVE, q['question'])
        retry.problem(self.flow, publishretry.STEP, EPIC, 'another-cause', 'a push failed')
        other = f'{publishretry.STEP}:{EPIC}:another-cause'
        new = self.request(200, 20, head=old)  # it has the move, and not the work of story 3
        self.answer(q, TRY_AGAIN)
        self.assertIsNone(self.step())  # the answer
        question = self.asks_for_parts()['question']
        self.assertIn('the merge of these stories: 3', question)
        self.assertNotIn(mergedrequest.DESIGN_MOVE, question)
        # only the one of the older request is solved, and not a problem with another cause
        self.assertEqual(retry.problems(self.flow)[other]['state'], retry.OPEN)
        retry.solved(self.flow, other, 'the test is over')
        found = self.open_problem()
        self.assertIn(new['url'], found['action'])
        self.assertEqual(self.recorded(), row['url'])  # only a complete request is recorded

    def test_a_failed_read_of_the_newer_requests_is_a_failed_read_of_the_request(self):
        self.lacks_a_story()
        before = self.untouched()
        # the first list of each read is the one of `find`
        self.requests.list_errors += ['', 'HTTP 502: Bad Gateway'] * 2
        self.assertIsNone(self.go(2))
        self.assertEqual((self.epic_ask()[0], self.untouched(), len(self.open_problem()['tries']),
                          self.requests.list_errors), ('epic-publish', before, 2, []))

    def test_a_dirty_worktree_ends_the_flow_with_no_worktree_problem_and_no_question(self):
        self.merge_on_host()
        path, before = self.dirty(), self.untouched()
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        self.is_done(self.settle())
        self.assertEqual([row for row in retry.problems(self.flow).values()
                          if row['class'] == 'worktree'], [])
        self.assertEqual((self.open_questions(), self.untouched(), path.exists()),
                         ([], before, True))

    def test_a_publish_reads_the_merged_request_first(self):
        self.merge_on_host()
        with flows.edit_flow(self.flow) as info:
            info['epic']['proof'] = {}  # as a kill leaves it
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        with mock.patch.object(epicready, 'sync_due', return_value=False), \
                mock.patch.object(steps, 'publish_epic', wraps=REAL_PUBLISH) as publish:
            self.is_done(self.step())
        publish.assert_not_called()
        self.assertEqual(len(self.requests.creates), 1)

    def merged_behind_the_gate(self):
        """The owner merges the request at its head, after the gate merged the base: the checks of
        the newer head read `closed`. (The merged head, what must not change.)"""
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.assertIsNone(self.go(2))
        [row] = self.requests.rows
        merged_head = row['head'] = self.git.remote_head()
        self.git.move_base({'base.txt': 'x\n'})
        with conductrec.edit(self.flow) as rec:
            rec['epic']['synced'] = None
        self.assertIsNone(self.step())  # the gate merges the base: a head after the merged one
        row['state'] = 'merged'  # after the sync of the pass
        autopilot_epicgit.git(self.repo, 'merge', '-q', '--no-ff', '-m', 'merge the request',
                              merged_head)
        autopilot_epicgit.git(self.repo, 'push', '-q', 'origin', self.branch)
        before = self.untouched()
        self.head_checks(run_check('SUCCESS'), state='MERGED', head=merged_head)
        return merged_head, before

    def test_checks_that_read_closed_read_the_merged_request_first(self):
        merged_head, before = self.merged_behind_the_gate()
        with mock.patch.object(epicready, 'sync_due', return_value=False):
            self.is_done(self.settle())
        self.assertEqual((self.untouched(), self.open_questions()), (before, []))
        self.assertEqual(self.flow_proof()[1]['head'], merged_head)
        self.assertEqual(retry.problems(self.flow), {})

    def test_a_failed_read_after_closed_checks_writes_no_problem_and_asks_nothing(self):
        self.merged_behind_the_gate()
        self.requests.view_errors.append('HTTP 502: Bad Gateway')
        with mock.patch.object(epicready, 'sync_due', return_value=False):
            self.assertIsNone(self.step())
        self.assertEqual((self.requests.view_errors, self.open_questions(),
                          retry.problems(self.flow)), ([], [], {}))
        self.is_done(self.settle())

    def test_a_request_is_not_taken_without_a_merged_verdict_or_in_a_held_flow(self):
        row = self.merge_on_host()
        epic = flows.load_flow(self.flow)['epic']

        def refused(word):
            found, why = mergedrequest.take(self.flow)
            self.assertIsNone(found)
            self.assertIn(word, why)
            self.assertEqual(flows.load_flow(self.flow)['epic'], epic)

        self.head_checks(run_check('SUCCESS'))  # the read of the checks says open
        refused(row['url'])
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        for name, value, word in (('state', 'paused', 'paused'),
                                  ('taken_over', 'other-flow', 'other-flow')):
            with self.subTest(name):
                with flows.edit_flow(self.flow) as info:
                    old = info.get(name)
                    info[name] = value
                refused(word)
                with flows.edit_flow(self.flow) as info:
                    info[name] = old

    def test_a_blocked_story_gives_no_design_move_part_and_a_story_left_gives_no_read(self):
        row = self.merge_on_host()
        row['head'] = flows.load_flow(self.flow)['steps']['1']['merged_sha']  # before the move
        with flows.edit_flow(self.flow) as info:
            info['steps']['3'] = {**info['steps']['3'], 'state': 'blocked', 'merged_sha': None}
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        info = flows.load_flow(self.flow)
        self.assertNotIn(mergedrequest.DESIGN_MOVE, mergedrequest.look(self.flow, info).parts)
        self.assertEqual(mergedrequest.lost_move(
            {**info, 'design': {'path': 'docs/designs/20261201-no.md'}},
            self.git.worktree, row['head']), ())
        with flows.edit_flow(self.flow) as info:
            info['steps']['3']['state'] = 'queued'
        with mock.patch.object(mergedrequest, 'take') as take:
            conductepic.base(self.conductor, flows.load_flow(self.flow))
        take.assert_not_called()

    def test_a_dirty_worktree_with_a_missing_part_writes_both_problems_and_asks_once(self):
        self.merge_on_host()
        self.merged(self.git.work({'late.txt': 'x\n'}), '3')
        self.dirty()
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        self.go(2)
        self.assertEqual(self.epic_ask()[0], 'epic-user')
        self.assertEqual(sorted(row['class'] for row in retry.problems(self.flow).values()
                                if row['state'] == retry.OPEN), ['publish', 'worktree'])

    def test_the_last_request_takes_a_complete_merged_request(self):
        row = self.merge_on_host()
        with flows.edit_flow(self.flow) as info:
            info['epic']['proof'] = {}
        before = self.untouched()
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        waits = (epicready.WAIT, f'{prhost.LOOKUP_FAILED}: HTTP 502: Bad Gateway')
        with mock.patch.object(epicready, 'prove', return_value=waits):
            self.assertFalse(epicdirty.last_request(self.flow, flows.load_flow(self.flow)))
        self.assertTrue(epicdirty.last_request(self.flow, flows.load_flow(self.flow)))
        info = flows.load_flow(self.flow)
        self.assertEqual((info['epic']['pr'], info['epic']['proof']['head'], self.untouched()),
                         (row['url'], row['head'], before))
        self.assertTrue(flowdone.epic_published(info))
        self.assertEqual(self.notes(epicdirty.OPENED) + self.notes(epicdirty.NOT_OPENED), [])

    def test_the_last_request_with_a_missing_part_writes_the_problem_and_opens_nothing(self):
        self.merge_on_host()
        self.merged(self.git.work({'late.txt': 'x\n'}), '3')
        before = self.untouched()
        self.assertTrue(epicdirty.last_request(self.flow, flows.load_flow(self.flow)))
        self.assertIn('the merge of these stories: 3', self.open_problem()['what'])
        self.assertEqual((self.untouched(), self.flow_proof()[1], self.open_questions()),
                         (before, {}, []))

    def test_a_failed_read_merges_no_base_and_asks_after_the_last_try(self):
        self.merge_on_host()
        before = self.untouched()
        self.requests.view_errors += ['HTTP 502: Bad Gateway'] * 2
        self.assertIsNone(self.go(2))
        why, q = self.epic_ask()
        self.assertEqual((why, self.untouched(), len(self.open_problem()['tries'])),
                         ('epic-publish', before, 2))
        self.answer(q, TRY_AGAIN)
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        self.is_done(self.settle())
        self.assertEqual(self.untouched(), before)

    def test_a_live_session_holds_the_end_with_one_read_of_the_request_for_each_poll(self):
        self.merge_on_host()
        live = self.session('20261210-230000-run-live', 'run', '3', self.repo)
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        tick = self.clock()
        with mock.patch.object(ciwait, 'POLL_S', 3600), \
                mock.patch.object(prhost, 'find', wraps=prhost.find) as find:
            self.assertIsNone(self.step())
            reads = find.call_count
            self.assertTrue(reads)
            self.assertIsNone(self.go(3))
            self.assertEqual(find.call_count, reads)
            self.end(live)
            tick(60)
            self.is_done(self.step())

    def merged_during_a_fix_of_the_checks(self):
        """The gate merges the base, and the checks of this head fail. The fix only merges the base
        again. The owner merges the request at the head before both merges, so the CI record of the
        failed head keeps its result."""
        autopilot_fence.limits(self, publish_retries=1, publish_retry_delay='0s',
                               decision_retry_delay='0s')
        self.go(1)  # the publish
        old = self.git.remote_head()
        self.git.move_base({'early.txt': 'x\n'})
        with conductrec.edit(self.flow) as rec:
            rec['epic']['synced'] = None
        self.go(1)  # the gate merges the base
        self.head_checks(run_check('FAILURE'))
        self.go(3)
        ref = self.ref(CI)
        self.git.move_base({'base.txt': 'x\n'})
        wt = self.git.worktree
        autopilot_epicgit.git(wt, 'fetch', '-q', 'origin')
        autopilot_epicgit.git(wt, 'merge', '-q', '--no-ff', '-m', 'the base',
                              f'origin/{self.branch}')
        autopilot_epicgit.git(wt, 'push', '-q', 'origin', autopilot_epicgit.BRANCH)
        [row] = self.requests.rows
        row.update(state='merged', head=old)
        autopilot_epicgit.git(self.repo, 'merge', '-q', '--no-ff', '-m', 'merge the request', old)
        autopilot_epicgit.git(self.repo, 'push', '-q', 'origin', self.branch)
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'merged the base'})
        self.head_checks(run_check('SUCCESS'), state='MERGED', head=old)

    def test_a_live_session_during_a_fix_delays_the_end_and_does_not_stop_it(self):
        self.merged_during_a_fix_of_the_checks()
        live = self.session('20261210-230000-run-live', 'run', '3', self.repo)
        tick = self.clock()
        with mock.patch.object(ciwait, 'POLL_S', 3600), \
                mock.patch.object(prhost, 'find', wraps=prhost.find) as find:
            for _ in range(3):  # the check of the fix reads the checks POLL_S after the model
                if not find.call_count:
                    tick(61)
                    self.assertIsNone(self.step())
            reads = find.call_count
            self.assertTrue(reads)
            self.assertIsNone(self.go(3))
            self.assertEqual(find.call_count, reads)  # no host read in each pass
            self.end(live)
            for _ in range(2):  # passes inside POLL_S do not move the next read
                tick(24)
                self.assertIsNone(self.step())
            tick(24)
            self.is_done(self.step())

    def test_a_failed_read_during_a_fix_follows_the_retry_rule(self):
        self.merged_during_a_fix_of_the_checks()
        self.requests.view_errors += ['HTTP 502: Bad Gateway'] * 2
        self.go(3)
        why, q = self.epic_ask()
        self.assertEqual((why, len(self.open_problem()['tries'])), ('epic-publish', 2))
        self.answer(q, TRY_AGAIN)
        self.is_done(self.settle())


class BaseLimit(GateCase):
    """The new heads that come only from the base: the common `retries` limits them."""

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, retries=2)
        self.moves = 0
        self.head_checks(run_check(status='IN_PROGRESS'))

    def move(self):
        """The base moves, and the gate makes one pass. The merges of the base so far."""
        self.moves += 1
        self.git.move_base({f'base{self.moves}.txt': 'x\n'})
        self.assertIsNone(self.step())
        return self.merge_commits()

    def test_the_driver_judges_the_last_head_after_the_limit(self):
        self.assertEqual([self.move() for _ in range(4)], [1, 2, 2, 2])
        last = self.git.head()
        self.assertEqual((self.epic_ci()['sha'], self.git.remote_head()), (last, last))
        [note] = self.notes(conductepic.LAST_HEAD)  # one note for the head
        self.assertEqual(note['reason'], last)
        self.head_checks(run_check('SUCCESS'))
        self.go(2)  # the last look finds the moved base: one more merge, with new checks
        self.assertEqual(self.merge_commits(), 3)
        self.is_open()
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.merge_commits(), 3)

    def test_with_no_retries_the_base_comes_in_one_time(self):
        autopilot_fence.limits(self, retries=0)
        self.assertEqual([self.move() for _ in range(3)], [1, 1, 1])
        self.assertEqual(self.git.remote_head(), self.git.head())
        [note] = self.notes(conductepic.LAST_HEAD)
        self.assertEqual(note['reason'], self.git.head())

    def test_a_kill_after_the_merge_still_counts_it_and_the_restart_pushes_it(self):
        def crash(point):
            if point == 'epic-sync.merged':
                raise end_tests.Killed(point)
        for merges in (1, 2):
            self.git.move_base({f'killed{merges}.txt': 'x\n'})
            with mock.patch.object(common, 'crash_point', crash), \
                    self.assertRaises(end_tests.Killed):
                self.step()
            self.restart()
            self.assertEqual(self.merge_commits(), merges)
            self.assertNotEqual(self.git.remote_head(), self.git.head())
        self.assertEqual(self.move(), 2)  # no third merge
        self.assertEqual(self.git.remote_head(), self.git.head())  # and the second one is pushed

    def test_a_fix_starts_the_count_again(self):
        self.assertEqual([self.move() for _ in range(3)], [1, 2, 2])
        self.head_checks(run_check('FAILURE'))
        self.go(2)
        ref = self.ref(CI)
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'started the job again'})
        self.head_checks(run_check('SUCCESS'))
        fixed = self.git.head()
        self.assertIsNone(self.step())
        self.assertEqual(self.record()['epic']['base_since'], fixed)  # it made no commit
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.assertEqual([self.move() for _ in range(3)], [3, 4, 4])

    def test_try_again_of_the_owner_starts_the_count_and_the_wait_again(self):
        self.assertEqual([self.move() for _ in range(3)], [1, 2, 2])
        self.head_checks(state='CLOSED')
        self.go(2)
        began = self.head_record()['t']
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.answer(self.epic_ask()[1], TRY_AGAIN)
        self.assertIsNone(self.step())
        self.assertGreater(self.head_record()['t'], began)
        self.assertIsNone(self.head_record()['result'])
        self.assertEqual(self.move(), 3)

    def test_a_merge_with_a_signature_counts_when_git_shows_signatures(self):
        self.assertEqual(self.move(), 1)
        folder = self.git.worktree
        body = subprocess.run(['git', 'cat-file', 'commit', 'HEAD'], cwd=folder, check=True,
                              capture_output=True).stdout
        # a false SSH signature: Git writes a line for it into `git log`, and starts no program
        signature = (b'\ngpgsig -----BEGIN SSH SIGNATURE-----\n AAAA\n'
                     b' -----END SSH SIGNATURE-----\n\n')
        signed = subprocess.run(['git', 'hash-object', '-t', 'commit', '-w', '--stdin'], cwd=folder,
                                input=body.replace(b'\n\n', signature, 1), check=True,
                                capture_output=True).stdout.decode().strip()
        autopilot_epicgit.git(folder, 'update-ref', 'HEAD', signed)
        autopilot_epicgit.git(folder, 'config', 'log.showSignature', 'true')
        self.assertEqual(epicsync.base_merges(flows.load_flow(self.flow), 2), 1)

    def test_a_commit_that_is_no_merge_of_the_base_ends_the_count(self):
        self.assertEqual([self.move() for _ in range(3)], [1, 2, 2])
        self.git.work({'user.txt': 'x\n'}, 'a push of the user')
        self.assertEqual([self.move() for _ in range(3)], [3, 4, 4])


class LastLook(GateCase):
    """The gate reads the remote, the conflict state and the checks again before the flow is `done`."""

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, decision_retry_delay='0s', host_retries=1)
        self.head_checks(run_check('SUCCESS'))

    def after_ready(self, *acts):
        """Each read of the gate that says `ready` runs the next one of acts: it comes after the ready
        result and before the last look. The list of the acts that are left: a test can add one."""
        read, left = epicready.read, list(acts)

        def call(*args):
            verdict = read(*args)
            if verdict['kind'] == epicready.READY and left:
                left.pop(0)()
            return verdict
        patcher = mock.patch.object(epicready, 'read', call)
        patcher.start()
        self.addCleanup(patcher.stop)
        return left

    def silent_host(self):
        """The host gives no answer to a read of the checks. The proof read gets its answer. The patch
        that ends it with `stop`."""
        patcher = mock.patch.object(cihost, 'read', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        return patcher

    def stages(self):
        return [d['epic_stage'] for d in epicstage.entries(self.flow)]

    def not_ready(self):
        """The flow is open, with no news `ready to merge` and no question."""
        self.is_open()
        self.assertNotIn(epicstage.READY, self.stages())

    def last_merge(self):
        return self.record()['epic'].get('last_merge')

    def test_a_base_that_moves_after_the_ready_result_is_merged_and_its_checks_are_read(self):
        self.after_ready(lambda: self.git.move_base({'late.txt': 'x\n'}))
        self.go(2)
        self.not_ready()
        self.assertIsNone(self.step())
        self.assertEqual((self.merge_commits(), self.git.remote_head()), (1, self.git.head()))
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.go(2)
        self.not_ready()
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual((self.merge_commits(), self.last_merge()), (1, None))  # below the limit
        self.assertEqual(self.stages(),
                         ['final-checks', 'waiting', 'base-merged', 'waiting', 'ready'])

    def at_the_limit(self):
        """With `retries = 0`, the gate merged the base one time, and the checks of this head pass."""
        autopilot_fence.limits(self, retries=0)
        self.git.move_base({'first.txt': 'x\n'})
        self.assertIsNone(self.step())
        self.assertEqual(self.merge_commits(), 1)
        self.head_checks(run_check('SUCCESS'))

    def test_with_no_retries_an_end_gets_one_more_merge_and_no_third_one(self):
        self.at_the_limit()
        self.after_ready(lambda: self.git.move_base({'second.txt': 'x\n'}),
                         lambda: self.git.move_base({'third.txt': 'x\n'}))
        self.assertIsNone(self.step())
        self.assertEqual(self.last_merge(), {'end': 0, 'due': True, 'head': self.git.head()})
        self.assertIsNone(self.step())
        self.assertEqual((self.merge_commits(), self.last_merge()), (2, {'end': 0, 'due': False}))
        self.not_ready()
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.step())  # the base moved again: the state and the checks of the head decide
        self.assertEqual(self.merge_commits(), 2)

    def test_a_read_of_the_base_with_no_answer_does_not_use_the_one_more_merge(self):
        silent, hosts, real = [], [], epicstory.ahead

        def ahead(info, name):
            return None if name == self.branch and silent and silent.pop() else real(info, name)
        self.at_the_limit()
        self.after_ready(lambda: silent.append(True), lambda: hosts.append(self.silent_host()))
        with mock.patch.object(epicstory, 'ahead', ahead):
            self.assertIsNone(self.step())
        self.assertEqual((silent, self.last_merge()['due']), ([], True))
        self.assertIsNone(self.step())  # the base did not move, and the host holds the end
        self.assertEqual((self.merge_commits(), self.last_merge()), (1, None))
        self.git.move_base({'second.txt': 'x\n'})
        hosts[0].stop()
        self.go(3)
        self.assertEqual((self.merge_commits(), self.last_merge()), (2, {'end': 0, 'due': False}))
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())

    def test_the_next_end_of_the_flow_gets_its_own_merge(self):
        self.at_the_limit()
        with conductrec.edit(self.flow) as rec:
            rec['epic']['last_merge'] = {'end': 0, 'due': False}  # of the end before
        with flows.edit_flow(self.flow) as info:
            info['ends'] = 1
        self.after_ready(lambda: self.git.move_base({'second.txt': 'x\n'}))
        self.go(2)
        self.assertEqual((self.merge_commits(), self.last_merge()), (2, {'end': 1, 'due': False}))

    def test_a_kill_in_the_one_more_merge_makes_no_second_one(self):
        def crash(point):
            if point == 'epic-sync.merged':
                raise end_tests.Killed(point)
        self.at_the_limit()
        self.after_ready(lambda: self.git.move_base({'second.txt': 'x\n'}))
        self.assertIsNone(self.step())
        with mock.patch.object(common, 'crash_point', crash), \
                self.assertRaises(end_tests.Killed):
            self.step()
        self.restart()
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual((self.merge_commits(), self.last_merge()), (2, {'end': 0, 'due': False}))
        self.assertEqual(self.git.remote_head(), self.git.head())

    def test_a_conflict_of_the_one_more_merge_starts_a_decision(self):
        self.git.work({'README.md': 'epic text\n'})
        self.at_the_limit()
        self.after_ready(lambda: self.git.move_base({'README.md': 'base text\n'}))
        self.go(2)
        ref = self.ref(MERGE)
        self.assertEqual((self.git.merge_open(), self.last_merge()),
                         (True, {'end': 0, 'due': False}))
        self.git.model_merges(resolve={'README.md': 'both\n'})
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'merged the base and pushed'})
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.stages()[-2:], ['conflict-fixed', 'ready'])

    def test_a_push_of_the_user_after_the_ready_result_is_taken_and_its_checks_are_read(self):
        pushed = []
        self.after_ready(lambda: pushed.append(self.git.clone_pushes({'user.txt': 'x\n'})))
        self.go(3)
        self.not_ready()
        self.assertEqual((self.git.head(), self.epic_ci()['sha'], self.merge_commits()),
                         (pushed[0], pushed[0], 0))
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())

    def test_a_remote_that_gives_no_answer_waits_and_a_later_pass_ends_the_flow(self):
        away = self.git.remote.with_name('away.git')
        self.after_ready(lambda: self.git.remote.rename(away))
        with mock.patch.dict('os.environ', {'AUTOPILOT_NET_CHECK': 'off'}):
            self.go(3)
        self.not_ready()
        self.assertEqual(len(self.network_waits()), 1)  # the wait of the step `base`
        away.rename(self.git.remote)
        self.is_done(self.settle())
        self.assertEqual(self.network_waits(), {})

    def test_a_base_that_cannot_be_fetched_at_the_limit_follows_the_retry_rule_of_the_sync(self):
        self.at_the_limit()
        autopilot_fence.limits(self, retries=0, publish_retries=1, publish_retry_delay='0s')
        # a commit that the repository of the flow does not have yet
        self.after_ready(lambda: self.git.clone_pushes({'second.txt': 'x\n'}, branch=self.branch))
        with mock.patch.object(remotes, 'fetch_pushed',
                               return_value=(1, 'HTTP 502: Bad Gateway')) as fetch:
            self.assertIsNone(self.step())
            self.assertEqual((self.last_merge(), fetch.call_count),
                             ({'end': 0, 'due': True, 'head': self.git.head()}, 1))
            self.go(2)
            self.assertEqual((self.epic_ask()[0], fetch.call_count), ('epic-publish', 3))
        self.assertNotIn(epicstage.READY, self.stages())
        self.answer(self.epic_ask()[1], TRY_AGAIN)
        self.go(2)
        self.assertEqual((self.merge_commits(), self.last_merge()), (2, {'end': 0, 'due': False}))
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())

    def test_no_answer_of_the_host_waits_and_a_later_pass_ends_the_flow(self):
        hosts = []
        self.after_ready(lambda: hosts.append(self.silent_host()))
        self.go(2)
        self.not_ready()
        self.assertEqual(self.head_record()['result'], None)  # the old `passed` does not count
        self.assertEqual(self.notes(conductepic.WAITING)[-1]['text'], conductepic.WAITING)
        self.assertEqual(self.conductor.end_held[0], (EPIC_PR, self.git.head()))
        hosts[0].stop()
        self.is_done(self.settle())
        self.assertEqual(self.stages(), ['final-checks', 'waiting', 'ready'])

    def test_a_host_that_never_answers_after_the_ready_result_asks_the_user(self):
        hosts = []
        self.after_ready(lambda: hosts.append(self.silent_host()))
        self.go(3)
        self.not_ready()  # the first failed read has a retry
        self.assertIsNone(self.step())
        self.assertEqual((self.epic_ask()[0], self.head_record()['result']),
                         ('epic-user', 'unknown'))
        self.assertNotIn(epicstage.READY, self.stages())
        hosts[0].stop()
        self.answer(self.epic_ask()[1], TRY_AGAIN)
        self.is_done(self.settle())

    def test_a_check_that_fails_after_the_ready_result_is_corrected_before_the_news(self):
        self.after_ready(lambda: self.head_checks(run_check('FAILURE')))
        self.go(2)
        ref = self.ref(CI)
        self.not_ready()
        self.git.work({'fix.txt': 'fixed\n'})
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.stages(), ['final-checks', 'waiting', 'checks-fixed', 'ready'])
        self.assertEqual(self.decisions(CI), [ref])

    def test_a_conflict_after_the_ready_result_starts_a_decision(self):
        self.after_ready(lambda: self.head_checks(run_check('SUCCESS'), merge='conflict'))
        self.go(2)
        ref = self.ref(MERGE)
        self.not_ready()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'merged the base'})
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.stages(), ['final-checks', 'waiting', 'conflict-fixed', 'ready'])

    def test_a_check_that_only_the_user_can_change_asks_at_the_last_look(self):
        self.after_ready(lambda: self.head_checks(state='CLOSED'))
        self.go(2)
        self.assertEqual(self.epic_ask()[0], 'epic-user')
        self.assertNotIn(epicstage.READY, self.stages())

    def test_an_open_question_stays_while_the_last_look_is_not_clean(self):
        def ask():
            self.assertIsNone(conductepicask.ask_epic(self.conductor, 'epic-publish'))
            return self.epic_ask()[1]

        def stays(q):
            why, found = self.epic_ask()  # the timer of the question runs
            self.assertEqual((why, found['qid']), ('epic-publish', q['qid']))

        self.head_checks(run_check(status='IN_PROGRESS'))
        self.go(2)
        q, hosts = ask(), []
        acts = self.after_ready(lambda: hosts.append(self.silent_host()))
        self.head_checks(run_check('SUCCESS'))
        self.assertIsNone(self.step())  # no answer of the host
        stays(q)
        hosts[0].stop()
        before = self.record()['epic']
        acts.append(lambda: self.git.move_base({'late.txt': 'x\n'}))
        self.go(3)  # the base moved
        self.assertEqual(acts, [])
        stays(q)
        self.assertEqual((self.record()['epic'], self.merge_commits()), (before, 0))
        self.answer(q, TRY_AGAIN)
        self.go(2)  # the answer, then the base merge
        self.assertEqual(self.merge_commits(), 1)
        q = ask()
        self.head_checks(run_check('SUCCESS'))
        acts.append(lambda: self.head_checks(run_check('FAILURE')))
        self.go(3)  # a check failed
        stays(q)
        self.assertEqual((self.decisions(CI), self.head_record()['result']), ([], 'failed'))
        self.assertNotIn(epicstage.READY, self.stages())


class TwoEpics(GateCase):
    """The owner merges another epic while this one still runs."""

    def test_the_merge_of_the_other_epic_is_taken_and_its_conflict_is_corrected(self):
        self.edit_step('3', state='running')
        live = self.session('20261229-230000-run-live', 'run', '3', self.repo)
        self.git.work({'README.md': 'epic text\n'})
        self.git.other_epic({'README.md': 'other text\n'})
        self.go(1)
        base = self.git.owner_merges()
        self.go(2)
        self.assertEqual((self.epics, self.merge_commits(), self.git.merge_open()),
                         ([], 0, False))  # a story runs: the gate did not start
        self.end(live)
        self.set_done(self.flow, '3')
        self.assertIsNone(self.step())  # the merge of the base stops on the conflict
        ref = self.ref(MERGE)
        self.git.model_merges(resolve={'README.md': 'both\n'})
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'merged the base and pushed'})
        self.go(2)
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        autopilot_epicgit.git(self.git.worktree, 'merge-base', '--is-ancestor', base,
                              self.git.remote_head())
        self.assertEqual((flows.load_flow(self.flow)['result'], flows.flow_questions(self.flow)),
                         ('complete', []))  # no question at all, so no answer
        lines = [d['epic_stage'] for d in epicstage.entries(self.flow)]
        self.assertEqual((lines[0], lines[-1], lines.count('conflict-fixed')),
                         ('final-checks', 'ready', 1))


class Checks(GateCase):
    """Failed checks of the final request."""

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, decision_retry_delay='0s', fix_retries=1)  # two attempts

    def fix_problems(self):
        """(id, state, action of the owner) of each problem of a fix cycle."""
        return [(pid, note['state'], note['action'])
                for pid, note in retry.problems(self.flow).items() if note['class'] == 'fix']

    def failed(self):
        """The request is published and its checks fail: the first decision runs."""
        self.head_checks(run_check('FAILURE'), run_check('SUCCESS'))
        self.go(3)
        return self.ref(CI)

    def test_failed_checks_are_corrected_and_the_flow_is_done(self):
        ref = self.failed()
        self.assertEqual(self.decision(ref)['subject'], {'story': EPIC, 'pr': EPIC_PR})
        head = self.git.work({'fix.txt': 'fixed\n'})  # the model fixes the cause and pushes
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.head_checks(run_check('SUCCESS'))
        self.assertEqual(self.git.head(), head)
        self.assertIsNone(self.step())  # the driver checked the fix
        self.assertEqual(len(self.notes(conductepic.CHECKS_FIXED)), 1)
        self.assertEqual(self.epic_ci()['sha'], head)  # the checks of the new head are read again
        self.is_done(self.step())
        self.assertEqual(self.decisions(CI), [ref])

    def wrong_fix(self):
        """The model says `fixed`, and the checks still fail."""
        self.model_ends(self.newest(CI, EPIC), {'outcome': 'fixed', 'summary': 'fixed it, it says'})
        self.head_checks(run_check('FAILURE'))
        self.go(2)

    def test_the_timer_gives_one_more_attempt_and_the_failed_checks_end_with_a_draft(self):
        self.failed()
        self.wrong_fix()
        self.wrong_fix()
        self.go(1)
        why, q = self.epic_ask()
        self.assertEqual((why, q['options']), (CI, ['Stop the flow', 'Try again']))
        self.assertEqual(len(self.decisions(CI)), 2)  # no third attempt
        end_tests.timer_answer(self.flow, q['qid'])
        self.go(3)
        self.assertEqual(len(self.decisions(CI)), 3)
        self.wrong_fix()
        self.go(1)
        info = flows.load_flow(self.flow)  # no second question: the flow ended
        self.assertEqual((info['state'], info['result'], self.record()['state'],
                          self.open_questions()), ('done', 'incomplete', 'done', []))
        self.assertEqual((self.epic_drafts, self.notes(conductepic.READY)), ([False], []))
        draft, text = self.final_request()
        self.assertEqual((draft, self.final_writes), (True, ['text', 'draft']))
        self.assertTrue(text.startswith(f'{finalpr.START}\n**{finalpr.WARNING}.**'), text)
        self.assertIn('- **the epic**: `no fix attempt is left for the event ci-failed`', text)

    def test_try_again_starts_a_new_cycle_and_the_stop_of_the_user_stops_the_flow(self):
        ref = self.failed()
        for _ in (1, 2):
            self.model_ends(self.newest(CI, EPIC), {'outcome': 'fixed', 'summary': 'fixed it'})
            self.head_checks(run_check('FAILURE'))
            self.go(2)
        self.go(1)
        why, q = self.epic_ask()
        self.spend(EPIC)  # the answer of the owner also adds the starts of its attempt
        self.answer(q, TRY_AGAIN)
        self.go(3)
        self.assertEqual(len(self.decisions(CI)), 3)  # a new cycle: the next attempt started
        self.assertNotEqual(self.newest(CI, EPIC), ref)
        self.assertEqual(self.decision(self.newest(CI, EPIC))['grant'], {
            'question': q['qid'], 'by': 'user', 'starts': end_tests.fail_tests.STARTS})
        self.assertEqual(self.fix_problems(), [('fix:epic:ci-failed:0', 'open', EPIC_PR)])
        qid = self.model_gives_up(self.newest(CI, EPIC))  # its own driver question
        self.go(1)
        self.choose(qid, end_tests.STOP)
        self.assertEqual(self.step()['conductor'], 'stopped')

    def test_a_request_that_can_merge_solves_the_problem_of_its_fix_cycle(self):
        self.failed()
        for _ in (1, 2):
            self.model_ends(self.newest(CI, EPIC), {'outcome': 'fixed', 'summary': 'fixed it'})
            self.head_checks(run_check('FAILURE'))
            self.go(2)
        self.go(1)
        self.assertEqual([p[:2] for p in self.fix_problems()], [('fix:epic:ci-failed:0', 'open')])
        self.head_checks(run_check('SUCCESS'))  # the user corrected the cause by hand
        self.answer(self.epic_ask()[1], TRY_AGAIN)
        self.is_done(self.settle())
        self.assertEqual([p[:2] for p in self.fix_problems()], [('fix:epic:ci-failed:0', 'solved')])
        self.assertEqual(len(self.decisions(CI)), 2)  # no attempt for the answer: no cause is left

    def proofs(self, state='open'):
        """The problems of the final request with no proof: (what, the names of the checks)."""
        return [(note['what'], note['names']) for note in self.problems(state)
                if note['subject'] == EPIC]

    def test_a_required_check_that_never_runs_is_a_problem_and_a_question(self):
        self.head_checks(run_check('SUCCESS'), run_check(status='QUEUED', name='mac'))
        self.go(3)
        self.is_open()  # inside `ci_wait`
        self.no_ci_wait()
        self.go(2)
        self.assertEqual((self.epic_ask()[0], self.decisions(CI)), ('epic-user', []))
        what = conductasks.WITH_NO_PROOF['unfinished'][0]
        self.assertEqual(self.proofs(), [(what, ['mac'])])
        [line] = [d for d in epicstage.entries(self.flow) if d.get('epic_ref') == epicstage.USER]
        self.assertEqual(line['reason'], f'{EPIC_PR}: unfinished')
        self.restart()
        self.go(2)
        self.assertEqual((len(self.proofs()), len(self.open_questions())), (1, 1))
        self.head_checks(run_check('SUCCESS'), run_check('SUCCESS', name='mac'))
        self.answer(self.epic_ask()[1], TRY_AGAIN)
        self.is_done(self.settle())
        self.assertEqual((self.proofs(), self.proofs('solved')), ([], [(what, ['mac'])]))

    def test_host_reads_that_are_used_up_in_a_fix_ask_the_user_and_start_no_attempt(self):
        autopilot_fence.limits(self, decision_retry_delay='0s', fix_retries=1, host_retries=1)
        ref = self.failed()
        self.git.work({'fix.txt': 'fixed\n'})
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.answer_file.write_text('error')
        self.go(3)
        self.assertEqual((self.decision(ref)['problem'], self.decisions(CI)), ('unknown', [ref]))
        self.assertEqual(self.epic_ask()[0], 'epic-user')
        self.assertEqual(self.proofs(), [(conductasks.WITH_NO_PROOF['unknown'][0], [])])
        self.head_checks(run_check('SUCCESS'))
        self.answer(self.epic_ask()[1], TRY_AGAIN)
        self.is_done(self.settle())

    def test_a_lost_network_after_a_fix_waits_and_starts_no_attempt(self):
        ref = self.failed()
        head = self.git.work({'fix.txt': 'fixed\n'})
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.answer_file.write_text('error')
        with self.network_off(), mock.patch.object(decidecheck, 'time_left', return_value=0):
            self.go(3)  # `ci_wait` is over, but no read had an answer
        self.assertEqual((self.decision(ref)['problem'], self.epic_ci()['sha']), ('lookup', head))
        self.is_open()
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.decisions(CI), [ref])

    def test_the_wait_of_the_head_goes_on_in_the_fix_and_after_a_restart(self):
        ref = self.failed()
        self.git.work({'fix.txt': 'fixed\n'})
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.go(2)
        self.assertEqual(self.decision(ref)['state'], 'checking')
        began = self.head_record()['t']
        self.restart()
        self.head_checks(run_check('SUCCESS'), merge='unknown')
        self.assertIsNone(self.step())  # the fix is good, and the request has no merge state yet
        self.assertEqual((self.decision(ref)['outcome'], self.head_record()['result']),
                         ('fixed', 'passed'))
        self.go(2)
        self.is_open()
        self.assertEqual(self.head_record()['t'], began)
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.step())

    def test_a_job_that_runs_again_with_no_new_commit_is_a_fix(self):
        ref = self.failed()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'started the job again'})
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.go(2)
        self.assertEqual((self.decision(ref)['state'], self.head_record()['result']),
                         ('checking', None))
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.decision(ref)['outcome'], 'fixed')
        self.assertEqual(len(self.notes(conductepic.CHECKS_FIXED)), 1)

    def test_an_old_record_of_the_gate_keeps_its_start_and_its_open_fix(self):
        ref, head = self.failed(), self.git.head()
        rec = conductrec.read(self.flow)
        ci = {**self.epic_ci(), 't': 5, 'checks': {'result': 'failed', 'failed': 1, 'total': 2}}
        conductrec.update(self.flow, commits={}, stories={
            **rec['stories'], EPIC: {**rec['stories'][EPIC], 'ci': ci}})
        self.go(2)
        self.assertEqual(self.decisions(CI), [ref])  # the fix goes on, and no second one starts
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'started the job again'})
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(conductrec.commit(self.record(), head)['t'], 5)

    def test_checks_that_only_the_user_can_change_give_one_question(self):
        self.head_checks(state='CLOSED')
        self.go(3)
        why, q = self.epic_ask()
        self.assertEqual(why, 'epic-user')
        self.assertEqual(self.decisions(CI), [])  # no model starts
        [problem] = [found for found in retry.problems(self.flow).values()
                     if found['class'] == conductasks.PROOF]
        self.assertEqual(problem['action'], f'{prhost.REOPEN}: {EPIC_PR}')
        self.assertEqual(q['question'], conductasks.epic_text('epic-user', self.flow))
        self.assertTrue(q['context']['error'])
        self.assertIsNone(self.step())
        self.head_checks(run_check('SUCCESS'))
        self.answer(q, TRY_AGAIN)
        self.assertIsNone(self.step())
        self.assertIsNone(self.record()['epic']['ask'])
        self.is_done(self.settle())


class UserPush(GateCase):
    """The user pushes to `epic/<slug>` while a fix cycle is open: no model starts for the old commit,
    and the gate reads the checks of the push."""

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, decision_retry_delay='0s', fix_retries=1)  # two attempts

    def failed(self):
        """The checks of the request fail, and the model gives up: (its decision, its question)."""
        self.head_checks(run_check('FAILURE'))
        self.go(3)
        return self.gives_up(CI)

    def conflict(self, name='README.md'):
        """The base conflicts, and the model gives up with work in the open merge."""
        self.git.work({'README.md': 'epic text\n'})
        self.git.move_base({'README.md': 'base text\n'})
        self.assertIsNone(self.step())
        (self.git.worktree / name).write_text('half of the work\n', encoding='utf-8')
        autopilot_epicgit.git(self.git.worktree, 'add', '--', name)
        return self.gives_up(MERGE)

    def gives_up(self, event):
        ref = self.ref(event)
        qid = self.model_gives_up(ref)
        self.assertIsNone(self.step())  # the question waits for its answer
        return ref, qid

    def story_is_left(self):
        """Story 3 is open again: `base_cycle` goes on with the conflict, and not the gate."""
        self.edit_step('3', state='running')
        self.session('20261229-230000-run-live', 'run', '3', self.repo)

    def solved_in_a_clone(self, **more):
        """The push of a clone with the base and the solution of the conflict."""
        return self.git.clone_pushes({'README.md': 'both\n', **more}, base=True)

    def again(self, qid):
        """The user answers `Try the decision again`, and the conductor makes one pass."""
        self.choose(qid, conductprompt.RETRY)
        self.assertIsNone(self.step())

    def stages(self):
        return [d['epic_stage'] for d in epicstage.entries(self.flow)]

    def taken(self, head, event, refs):
        """The epic worktree has the push, a new cycle starts, and no decision came after refs."""
        self.assertEqual((self.git.head(), self.git.remote_head()), (head, head))
        self.assertEqual(self.decisions(event), refs)
        story = conductrec.story(self.record(), EPIC)
        self.assertEqual((conductfix.used(conductfix.entry_of(story, event)), story['ci'],
                          self.record()['epic']['synced']), (0, None, None))
        self.assertEqual([d['reason'] for d in self.notes(conductepicpush.PUSHED)], [head])
        self.assertEqual(self.open_questions(), [])

    def ends(self, event, refs):
        """The checks of the push pass, and the flow ends with no line of a fix."""
        self.head_checks(run_check('SUCCESS'))
        self.assertIsNone(self.step())  # the first read of a new head comes in the next pass
        self.assertEqual(self.epic_ci()['sha'], self.git.head())
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.decisions(event), refs)
        self.assertFalse({'checks-fixed', 'conflict-fixed'} & set(self.stages()))
        self.assertEqual(self.stages()[-1], 'ready')

    def not_taken(self, ref, event):
        """The push did not come in: the question `epic-publish`, and no model."""
        why, q = self.epic_ask()
        self.assertEqual((why, self.decisions(event)), ('epic-publish', [ref]))
        self.assertTrue(q['context']['error'])
        self.assertEqual((len(self.notes(conductepicpush.NOT_TAKEN)),
                          self.notes(conductepicpush.PUSHED)), (1, []))
        return q

    def test_a_push_from_a_clone_after_failed_checks_starts_no_model(self):
        ref, qid = self.failed()
        head = self.git.clone_pushes({'user.txt': 'x\n'})
        self.assertIsNone(self.step())
        self.assertNotEqual(self.git.head(), head)  # the question still waits
        self.again(qid)
        self.taken(head, CI, [ref])
        self.ends(CI, [ref])

    def test_a_push_from_the_epic_worktree_after_failed_checks_starts_no_model(self):
        ref, qid = self.failed()
        head = self.git.work({'user.txt': 'x\n'})
        self.again(qid)
        self.taken(head, CI, [ref])
        self.ends(CI, [ref])

    def test_a_push_from_a_clone_with_the_solution_ends_the_open_merge_and_saves_its_work(self):
        ref, qid = self.conflict()
        head = self.solved_in_a_clone()
        self.assertTrue(self.git.merge_open())
        self.again(qid)
        self.assertFalse(self.git.merge_open())
        self.taken(head, MERGE, [ref])
        [(folder, rec)] = openmerge.saves(self.flow, EPIC)
        self.assertEqual((rec['kind'], list(rec['files'])), (openmerge.BASE, ['README.md']))
        copy = folder / rec['files']['README.md']['staged']
        self.assertEqual(copy.read_text(encoding='utf-8'), 'half of the work\n')
        self.ends(MERGE, [ref])

    def test_a_later_conflict_does_not_get_the_saved_work_back(self):
        ref, qid = self.conflict()
        self.solved_in_a_clone()
        self.again(qid)
        self.git.move_base({'README.md': 'a later base text\n'})
        self.assertIsNone(self.step())
        self.assertTrue(self.git.merge_open())
        self.assertEqual(len(self.decisions(MERGE)), 2)  # a new conflict gets its own model
        [(_, rec)] = openmerge.saves(self.flow, EPIC)
        self.assertIsNone(rec['restored'])
        self.assertEqual(openmerge.epic_work(self.flow)['folders'], [])
        self.assertIn('a later base text', (self.git.worktree / 'README.md').read_text())

    def test_a_conflict_that_the_user_solved_in_the_epic_worktree_starts_no_model(self):
        ref, qid = self.conflict()
        head = self.git.model_merges(resolve={'README.md': 'both\n'})  # the user does it by hand
        self.again(qid)
        self.taken(head, MERGE, [ref])
        self.ends(MERGE, [ref])

    def test_a_push_before_the_first_attempt_starts_no_model(self):
        read, pushed = epicready.read, []

        def fails(*args):
            verdict = read(*args)
            if verdict['kind'] == epicready.FAILED and not pushed:
                pushed.append(self.git.clone_pushes({'user.txt': 'x\n'}))
            return verdict
        self.head_checks(run_check('FAILURE'))
        with mock.patch.object(epicready, 'read', fails):
            self.go(2)
        self.taken(pushed[0], CI, [])
        self.ends(CI, [])

    def test_a_solution_before_the_first_attempt_starts_no_model(self):
        pushed = []

        def conflicts(*args, **kwargs):
            out = REAL_SYNC(*args, **kwargs)
            if out['result'] == epicsync.CONFLICT:
                pushed.append(self.solved_in_a_clone())
            return out
        self.git.work({'README.md': 'epic text\n'})
        self.git.move_base({'README.md': 'base text\n'})
        with mock.patch.object(epicsync, 'sync', conflicts):
            self.assertIsNone(self.step())
        self.taken(pushed[0], MERGE, [])
        self.assertFalse(self.git.merge_open())

    def test_a_solution_while_a_story_is_left_starts_no_model(self):
        ref, qid = self.conflict()
        self.story_is_left()
        head = self.solved_in_a_clone()
        self.again(qid)
        self.taken(head, MERGE, [ref])
        self.assertFalse(openmerge.base_first(self.flow))  # the story merges go on

    def test_a_push_that_cannot_come_in_while_a_story_is_left_asks(self):
        ref, qid = self.conflict()
        self.story_is_left()
        self.solved_in_a_clone(**{'user.txt': 'x\n'})
        (self.git.worktree / 'user.txt').write_text('a file of the user\n', encoding='utf-8')
        self.again(qid)
        self.not_taken(ref, MERGE)

    def test_a_push_during_the_delay_of_the_model_starts_no_second_model(self):
        autopilot_fence.limits(self, decision_retry_delay='1h', fix_retries=1)
        self.head_checks(run_check('FAILURE'))
        self.go(3)
        ref = self.ref(CI)
        self.model_ends(ref, {'outcome': 'gave-up', 'summary': 'no answer'})
        self.assertIsNone(self.step())
        self.assertEqual(self.decision(ref)['state'], 'waiting')  # for the next start of the model
        head = self.git.clone_pushes({'user.txt': 'x\n'})
        self.assertIsNone(self.step())
        self.assertNotEqual(self.git.head(), head)  # the delay runs: no look at the remote
        with mock.patch.object(common, 'now', return_value=time.time() + 2 * 3600):
            self.assertIsNone(self.step())
        self.taken(head, CI, [ref])
        self.assertEqual(len(self.decision(ref)['starts']), 1)

    def test_a_push_before_try_again_of_the_limit_question_starts_no_model(self):
        self.head_checks(run_check('FAILURE'))
        self.go(3)
        for _ in (1, 2):
            self.model_ends(self.newest(CI, EPIC), {'outcome': 'fixed', 'summary': 'fixed it'})
            self.head_checks(run_check('FAILURE'))
            self.go(2)
        self.go(1)
        why, q = self.epic_ask()
        refs = self.decisions(CI)
        self.assertEqual((why, len(refs)), (CI, 2))
        head = self.git.clone_pushes({'user.txt': 'x\n'})
        self.answer(q, TRY_AGAIN)
        self.go(4)
        self.assertEqual((self.git.head(), self.decisions(CI)), (head, refs))
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual((self.decisions(CI), self.stages()[-1]), (refs, 'ready'))

    def test_a_commit_of_the_model_with_failed_checks_starts_the_next_attempt(self):
        self.head_checks(run_check('FAILURE'))
        self.go(3)
        ref = self.ref(CI)
        self.git.work({'fix.txt': 'wrong\n'})  # the model pushes it
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed it, it says'})
        self.head_checks(run_check('FAILURE'))
        self.go(2)
        self.assertEqual(len(self.decisions(CI)), 2)
        self.model_gives_up(self.newest(CI, EPIC))  # it makes no commit
        self.assertIsNone(self.step())
        story = conductrec.story(self.record(), EPIC)
        self.assertFalse(conductepicpush.user_pushed(CI, story, flows.load_flow(self.flow)))
        self.assertEqual(self.notes(conductepicpush.PUSHED), [])

    def lost_ref(self):
        """One pass whose kill comes after the start of the decision and before the save of its
        ref; then a new conductor."""
        with mock.patch.object(conductfix, 'save', side_effect=end_tests.Killed('save')), \
                self.assertRaises(end_tests.Killed):
            self.step()
        self.restart()

    def adopted(self, event):
        """The restart adopted the decision, and it took no push: its model can still work."""
        self.go(2)
        entry = conductfix.entry_of(conductrec.story(self.record(), EPIC), event)
        self.assertEqual((len(entry['refs']), entry['refs']), (1, self.decisions(event)))
        self.assertEqual(self.notes(conductepicpush.PUSHED), [])

    def test_a_decision_with_no_saved_ref_of_failed_checks_comes_before_a_push(self):
        self.head_checks(run_check('FAILURE'))
        self.step()  # the publish
        self.lost_ref()
        head = self.git.head()
        self.git.clone_pushes({'user.txt': 'x\n'})
        self.adopted(CI)
        self.assertEqual(self.git.head(), head)

    def test_a_decision_with_no_saved_ref_keeps_the_open_merge_at_a_push(self):
        self.git.work({'README.md': 'epic text\n'})
        self.git.move_base({'README.md': 'base text\n'})
        self.lost_ref()
        head = self.solved_in_a_clone()
        self.adopted(MERGE)
        self.assertTrue(self.git.merge_open())
        self.assertNotEqual(self.git.head(), head)
        self.assertEqual(openmerge.saves(self.flow, EPIC), [])

    def test_a_second_conflict_with_no_saved_ref_comes_before_the_push_of_its_commit(self):
        self.git.work({'README.md': 'epic text\n'})
        self.git.move_base({'README.md': 'base text\n'})
        self.assertIsNone(self.step())  # the first decision
        self.git.model_merges(push=False, resolve={'README.md': 'both\n'})
        story = conductrec.story(self.record(), EPIC)
        conductrec.update_story(self.flow, EPIC, fix=conductfix.with_taken(story, MERGE))
        self.git.move_base({'README.md': 'a later base text\n'})
        self.lost_ref()  # the sync pushes, conflicts again and starts the second decision
        remote = self.git.remote_head()
        self.git.model_merges(push=False, resolve={'README.md': 'all\n'})  # it still runs
        self.go(2)
        entry = conductfix.entry_of(conductrec.story(self.record(), EPIC), MERGE)
        self.assertEqual((len(entry['refs']), sorted(entry['refs'])),
                         (2, sorted(self.decisions(MERGE))))
        self.assertEqual(self.git.remote_head(), remote)
        self.assertEqual(self.notes(conductepic.CONFLICT_FIXED), [])

    def test_a_push_that_does_not_end_the_conflict_starts_a_model(self):
        ref, qid = self.conflict()
        self.git.clone_pushes({'user.txt': 'x\n'})  # it does not have the base
        self.again(qid)
        self.assertEqual(len(self.decisions(MERGE)), 2)
        self.assertTrue(self.git.merge_open())  # the next attempt goes on with it
        self.assertEqual((self.notes(conductepicpush.PUSHED), openmerge.saves(self.flow, EPIC)),
                         ([], []))

    def test_a_failed_save_keeps_the_merge_open_and_asks(self):
        ref, qid = self.conflict()
        head = self.solved_in_a_clone()
        with mock.patch.object(openmerge, 'write_record', side_effect=OSError('disk full')):
            self.again(qid)
        q = self.not_taken(ref, MERGE)
        self.assertTrue(self.git.merge_open())
        self.assertEqual((self.git.worktree / 'README.md').read_text(encoding='utf-8'),
                         'half of the work\n')
        self.answer(q, TRY_AGAIN)
        self.go(2)
        self.taken(head, MERGE, [ref])

    def test_a_failed_fast_forward_keeps_the_saved_work_and_asks(self):
        ref, qid = self.conflict()
        head, before = self.solved_in_a_clone(**{'user.txt': 'x\n'}), self.git.head()
        in_the_way = self.git.worktree / 'user.txt'
        in_the_way.write_text('a file of the user\n', encoding='utf-8')
        self.again(qid)
        q = self.not_taken(ref, MERGE)
        self.assertEqual((self.git.head(), self.git.merge_open(),
                          len(openmerge.saves(self.flow, EPIC))), (before, False, 1))
        self.assertEqual(in_the_way.read_text(encoding='utf-8'), 'a file of the user\n')
        in_the_way.unlink()
        self.answer(q, TRY_AGAIN)
        self.go(2)
        self.taken(head, MERGE, [ref])

    def test_a_lost_network_keeps_the_merge_open_and_a_later_pass_takes_the_push(self):
        ref, qid = self.conflict()
        head = self.solved_in_a_clone()
        with mock.patch.object(epicsync, 'fetched', return_value=(None, True)):
            self.again(qid)
        self.assertEqual((self.git.merge_open(), self.open_questions()), (True, []))
        self.assertIsNone(self.step())
        self.taken(head, MERGE, [ref])

    def test_the_stop_answer_of_the_user_wins_over_the_push(self):
        ref, qid = self.failed()
        before = self.git.head()
        self.git.clone_pushes({'user.txt': 'x\n'})
        self.choose(qid, end_tests.STOP)
        self.assertEqual(self.step()['conductor'], 'stopped')
        self.assertEqual((self.git.head(), self.decisions(CI)), (before, [ref]))
        self.assertEqual(self.notes(conductepicpush.PUSHED), [])

    def test_a_kill_after_the_save_or_after_the_fast_forward_takes_the_push_once(self):
        ref, qid = self.conflict()
        head = self.solved_in_a_clone()
        self.choose(qid, conductprompt.RETRY)
        self.killed(openmerge, 'save_and_abort')
        self.assertEqual((self.git.merge_open(), self.git.head() == head), (False, False))
        self.killed(epicsync, 'take_push')
        self.assertEqual(self.git.head(), head)
        self.killed(conductepicpush, 'save_epic')  # after the note, before the record of the story
        self.assertIsNone(self.step())
        self.taken(head, MERGE, [ref])
        self.assertEqual(len(openmerge.saves(self.flow, EPIC)), 1)
        self.ends(MERGE, [ref])

    def test_with_no_known_head_only_a_push_from_a_clone_counts(self):
        self.failed()
        info = flows.load_flow(self.flow)
        self.git.work({'user.txt': 'x\n'})
        story = conductrec.story(self.record(), EPIC)

        def pushed(**fields):
            return conductepicpush.user_pushed(CI, {**story, **fields}, info)
        self.assertTrue(pushed())
        self.assertFalse(pushed(ci=None))
        with mock.patch.object(conductfix, 'newest_record', return_value=None):
            self.assertFalse(pushed())  # the record of the decision cannot be read
            self.git.clone_pushes({'clone.txt': 'x\n'})
            self.assertTrue(pushed())


class Restart(GateCase):
    """A kill in the middle of the gate finds the same state again."""

    def test_a_kill_after_the_merge_of_the_base_pushes_and_merges_once(self):
        self.git.move_base({'base.txt': 'x\n'})
        self.killed(epicsync, 'merge_base')
        self.assertEqual((self.merge_commits(), self.git.remote_head() == self.git.head()),
                         (1, False))  # the merge exists, the push does not
        self.head_checks(run_check('SUCCESS'))
        self.assertIsNone(self.step())  # the rerun finds the merge, pushes it and publishes
        self.assertEqual((self.merge_commits(), len(self.epics)), (1, 1))
        self.assertEqual(self.git.remote_head(), self.git.head())
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.merge_commits(), 1)

    def test_a_kill_between_the_decision_and_its_record_starts_no_second_decision(self):
        self.head_checks(run_check('FAILURE'))
        self.step()  # the publish
        with mock.patch.object(conductfix, 'save', side_effect=end_tests.Killed('save')), \
                self.assertRaises(end_tests.Killed):
            self.step()  # the failed checks start the decision, and the record write is lost
        self.restart()
        self.assertEqual(len(self.decisions(CI)), 1)  # the start came before the record
        self.assertEqual(conductfix.entry_of(conductrec.story(self.record(), EPIC), CI)['refs'], [])
        self.go(2)
        self.assertEqual(len(self.decisions(CI)), 1)  # found again, not started again
        self.assertEqual(conductfix.entry_of(conductrec.story(self.record(), EPIC), CI)['refs'],
                         self.decisions(CI))

    def test_a_restarted_conductor_reads_the_request_again_and_ends_the_flow_once(self):
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.go(2)
        self.restart()
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(len(self.epics), 1)
        self.assertEqual(len(self.notes(conductepic.READY)), 1)


class Stages(GateCase):
    """The news lines of the gate (`epicstage`): the key `epic_stage`, each line once."""

    def stages(self):
        """The ids of the news lines in the flow log, in order."""
        return [d['epic_stage'] for d in epicstage.entries(self.flow)]

    def test_each_line_is_written_once_also_after_a_restart_of_the_conductor(self):
        self.git.move_base({'base.txt': 'x\n'})
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.go(3)
        self.assertEqual(self.stages(), ['final-checks', 'base-merged', 'waiting'])
        self.restart()
        self.go(3)  # the same state again: no second line
        self.assertEqual(self.stages(), ['final-checks', 'base-merged', 'waiting'])
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.step())
        self.restart()
        self.step()  # a conductor that starts for a done flow adds nothing
        self.assertEqual(self.stages(), ['final-checks', 'base-merged', 'waiting', 'ready'])
        [merged] = [d for d in epicstage.entries(self.flow) if d['epic_stage'] == 'base-merged']
        self.assertEqual(merged['epic_ref'], self.git.head())  # a merge commit makes a new line
        self.assertEqual(merged['text'], conductepic.BASE_MERGED)
        self.assertEqual(merged['by'], 'autopilot')

    def test_a_fix_gives_one_line_for_its_decision_and_a_kill_in_the_gap_adds_none(self):
        self.head_checks(run_check('FAILURE'))
        self.go(2)
        ref = self.ref(CI)
        self.git.work({'fix.txt': 'fixed\n'})
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.head_checks(run_check('SUCCESS'))
        with mock.patch.object(conductrec, 'update_story', side_effect=end_tests.Killed('save')), \
                self.assertRaises(end_tests.Killed):
            self.step()  # the line is written, and the record of the fix is lost
        self.restart()
        self.assertEqual(self.stages().count('checks-fixed'), 1)
        self.assertIsNone(self.step())  # the fix is checked again, and no second line is written
        self.assertEqual(self.stages().count('checks-fixed'), 1)
        [line] = [d for d in epicstage.entries(self.flow) if d['epic_stage'] == 'checks-fixed']
        self.assertEqual((line['epic_ref'], line['reason']), (ref, f'decision {ref}'))
        self.is_done(self.settle())
        self.assertEqual(self.stages()[-2:], ['checks-fixed', 'ready'])

    def test_a_conflict_fix_and_the_wait_after_it_are_new_lines(self):
        self.git.move_base({'README.md': 'base text\n'})
        self.git.work({'README.md': 'epic text\n'})
        self.step()
        ref = self.ref(MERGE)
        self.git.model_merges(resolve={'README.md': 'both\n'})
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'merged the base and pushed'})
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.go(3)
        self.assertEqual(self.stages(), ['final-checks', 'conflict-fixed', 'waiting'])
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual(self.stages()[-1], 'ready')

    def test_a_request_that_only_the_user_can_change_is_one_line_with_the_reason(self):
        self.head_checks(state='CLOSED')
        self.go(4)  # the first read waits for a result, then the question: no more lines after it
        self.assertEqual(self.stages(), ['final-checks', 'waiting', 'final-checks'])
        start, _, user = epicstage.entries(self.flow)
        self.assertEqual((start.get('epic_ref'), user['epic_ref']), (None, epicstage.USER))
        self.assertIn(EPIC_PR, user['reason'])
        self.assertEqual(self.epic_ask()[0], 'epic-user')

    def test_the_view_of_the_stage_follows_the_last_line_and_a_ready_epic_says_so(self):
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.go(2)
        shown = epicstage.view(epicstage.last(epicstage.entries(self.flow)))
        self.assertEqual((shown['stage'], shown['news'], shown['ready']),
                         ('final checks', 'waiting for the host', False))
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        shown = epicstage.view(epicstage.last(epicstage.entries(self.flow)))
        self.assertEqual((shown['news'], shown['ready']), ('ready to merge', True))


class ManualPublish(ProofCase):
    """`design publish` by hand in a flow with a conductor: it publishes, and the gate ends the flow."""

    def left_open(self, out):
        """The publish out opened or used a request with its proof, and the conductor has work left:
        the watchdog starts a lost one again."""
        info = flows.load_flow(self.flow)
        self.assertEqual((out['flow_done'], info['state'], info['epic']['pr'], 'result' in info),
                         (False, 'active', out['pr']['url'], False))
        self.assertTrue(flowdone.epic_published(info))
        self.assertTrue(info['reopened'])
        self.assertIsNotNone(conductrec.pending(self.flow, flowdone.flow_finished(info), info))

    def test_a_failed_check_after_the_publish_still_starts_its_fix(self):
        self.assertIsNone(flows.load_flow(self.flow).get('reopened'))
        self.left_open(steps.publish_epic(self.flow))
        self.head_checks(run_check('FAILURE'))
        self.assertIsNone(self.go(3))  # the gate reads the checks
        self.assertEqual((len(self.decisions(CI)), self.flow_proof()[0]), (1, 'active'))

    def test_the_gate_ends_the_flow_after_its_last_look_and_a_later_publish_keeps_the_end(self):
        self.left_open(steps.publish_epic(self.flow))
        with mock.patch.object(epicready, 'last_read', wraps=epicready.last_read) as look:
            self.is_proven()
        self.assertEqual(look.call_count, 1)
        ended = flows.load_flow(self.flow)
        out = steps.publish_epic(self.flow)  # a done flow stays done
        info = flows.load_flow(self.flow)
        self.assertEqual((out['flow_done'], info['state'], info['ends'], info.get('reopened')),
                         (True, 'done', ended['ends'], ended['reopened']))
        self.assertEqual(len(self.requests.creates), 1)

    def no_request(self):
        """No request tool: the question `epic-no-pr`. The id of it."""
        why = 'pushed only: install and log in to gh to open the pull request'
        with mock.patch.object(prhost, 'pr_tool', return_value=('github', why)):
            self.go(2)
        ask = self.record()['epic']['ask']
        self.assertEqual(ask['why'], 'epic-no-pr')
        return ask['qid']

    def published_by_hand(self):
        """The question `epic-no-pr`, then the user publishes. The id of it."""
        qid = self.no_request()
        self.left_open(steps.publish_epic(self.flow))
        return qid

    def is_complete(self):
        self.is_proven()
        self.assertEqual((flows.load_flow(self.flow)['result'], self.requests.rows[0]['draft'],
                          self.record()['epic']['ask'], self.open_questions()),
                         ('complete', False, None, []))

    def test_a_publish_ends_the_question_of_a_missing_request_and_the_gate_goes_on(self):
        self.published_by_hand()
        self.is_complete()

    def test_a_timer_answer_after_the_publish_does_not_finish_with_no_request(self):
        end_tests.timer_answer(self.flow, self.published_by_hand())
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.assertIsNone(self.go(3))
        self.assertEqual((self.flow_proof()[0], self.record()['epic']['ask']), ('active', None))
        self.is_complete()

    def test_a_timer_answer_while_the_publish_runs_does_not_finish_the_flow(self):
        qid = self.no_request()
        real, passes = prhost.create_pr, []

        def one_pass():
            end_tests.timer_answer(self.flow, qid)
            passes.append((self.step(), flows.load_flow(self.flow)['state']))

        def create_pr(*args, **kwargs):  # the publish holds its locks, and no request is recorded
            other = threading.Thread(target=one_pass)  # the conductor holds none of these locks
            other.start()
            other.join()
            return real(*args, **kwargs)

        with mock.patch.object(prhost, 'create_pr', create_pr):
            out = steps.publish_epic(self.flow)
        self.assertEqual(passes, [(None, 'active')])
        self.left_open(out)
        self.is_complete()

    def test_a_timer_answer_after_a_publish_with_no_proof_does_not_finish_the_flow(self):
        qid = self.no_request()
        with mock.patch.object(prhost, 'proof', return_value=(None, 'HTTP 502: Bad Gateway')):
            steps.publish_epic(self.flow)
        end_tests.timer_answer(self.flow, qid)
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.assertIsNone(self.go(3))
        self.assertEqual((flows.load_flow(self.flow)['state'], self.record()['epic']['ask']),
                         ('active', None))
        self.is_complete()

    def test_a_recorded_request_gets_no_question_that_can_finish_without_it(self):
        self.no_request()
        with mock.patch.object(prhost, 'proof', return_value=(None, 'HTTP 502: Bad Gateway')):
            steps.publish_epic(self.flow)
        why = 'pushed only: install and log in to gh to open the pull request'
        with mock.patch.object(prhost, 'pr_tool', return_value=('github', why)):
            self.go(3)  # the publish of the conductor records no request and no proof
        ask = self.record()['epic']['ask']
        self.assertEqual(ask['why'], 'epic-publish')
        end_tests.timer_answer(self.flow, ask['qid'])
        self.is_complete()

    def test_a_timer_answer_to_an_older_question_does_not_drop_its_recorded_request(self):
        qid = self.no_request()
        steps.publish_epic(self.flow)
        with flows.edit_flow(self.flow) as info:  # an older driver: recorded before its question
            info['epic']['published_at'] = 1
        with conductrec.edit(self.flow) as rec:
            rec['epic'].pop('tried', None)
        end_tests.timer_answer(self.flow, qid)
        self.head_checks(run_check(status='IN_PROGRESS'))
        self.assertIsNone(self.go(3))
        self.assertEqual((self.flow_proof()[0], self.record()['epic']['ask']), ('active', None))
        self.is_complete()

    def test_a_kill_before_the_ref_finds_the_fix_after_a_new_request(self):
        steps.publish_epic(self.flow)
        self.head_checks(run_check('FAILURE'))
        with mock.patch.object(conductfix, 'save', side_effect=end_tests.Killed('save')), \
                self.assertRaises(end_tests.Killed):
            self.go(3)  # the model starts, and the record write is lost
        self.requests.rows[0]['state'] = 'closed'
        self.requests.add(f'{Requests.GH}200')
        self.requests.rows[-1]['base'] = self.branch
        self.assertEqual(steps.publish_epic(self.flow)['pr']['url'], f'{Requests.GH}200')
        self.restart()
        self.go(2)  # its model still runs: no second one, and the gate waits
        entry = conductfix.entry_of(conductrec.story(self.record(), EPIC), CI)
        self.assertEqual((len(self.decisions(CI)), entry['refs']), (1, self.decisions(CI)))

    def test_a_publish_by_hand_before_the_question_counts(self):
        why = 'pushed only: install and log in to gh to open the pull request'
        tool, ask, out = prhost.pr_tool, conductprompt.driver_question, []

        def late_question(*args, **kwargs):  # after the publish of the conductor left its locks
            with mock.patch.object(prhost, 'pr_tool', tool):
                out.append(steps.publish_epic(self.flow))
            return ask(*args, **kwargs)

        with mock.patch.object(prhost, 'pr_tool', return_value=('github', why)), \
                mock.patch.object(conductprompt, 'driver_question', late_question):
            for _ in range(2):
                if not out:  # the pass that asks
                    self.step()
        self.left_open(out[0])
        end_tests.timer_answer(self.flow, self.record()['epic']['ask']['qid'])
        self.is_complete()

    def test_a_timer_answer_after_a_stopped_publish_finds_its_request(self):
        qid = self.no_request()

        def point(name):
            if name == 'design-publish.opened':  # the request is there, `epic.pr` is not
                raise end_tests.Killed(name)

        with mock.patch.object(common, 'crash_point', point), \
                mock.patch.object(journal.Journal, 'finish'), \
                self.assertRaises(end_tests.Killed):  # a SIGKILL leaves the journal
            steps.publish_epic(self.flow)
        self.assertIsNone(flows.load_flow(self.flow)['epic'].get('pr'))
        end_tests.timer_answer(self.flow, qid)
        self.restart()
        self.is_complete()
        self.assertEqual(len(self.requests.creates), 1)

    def stopped_after_create(self, error):
        """A publish by hand that opened its request and ended with error before the record. Its
        own cleanup runs, as after Ctrl-C."""
        qid = self.no_request()

        def point(name):
            if name == 'design-publish.opened':
                raise error(name)

        with mock.patch.object(common, 'crash_point', point), self.assertRaises(error):
            steps.publish_epic(self.flow)
        self.assertIsNone(flows.load_flow(self.flow)['epic'].get('pr'))
        return qid

    def finds_the_request(self, qid):
        end_tests.timer_answer(self.flow, qid)
        self.restart()
        self.is_complete()
        self.assertEqual(len(self.requests.creates), 1)

    def test_a_timer_answer_after_an_interrupted_publish_finds_its_request(self):
        self.finds_the_request(self.stopped_after_create(KeyboardInterrupt))

    def test_a_timer_answer_after_a_publish_that_failed_after_its_create_finds_it(self):
        self.finds_the_request(self.stopped_after_create(OSError))

    def test_a_timer_answer_after_a_stopped_publish_with_a_lost_journal_finds_it(self):
        qid = self.stopped_after_create(KeyboardInterrupt)
        path = journal.ops_dir(flow=self.flow) / f'{prhost.FINAL_KIND}.json'
        kept = path.read_bytes()
        path.unlink()  # the mirror still has it

        def restore(lost):
            if Path(lost) == path:
                path.write_bytes(kept)

        with mock.patch.object(common, 'on_lost', restore):
            self.finds_the_request(qid)

    def test_a_create_with_no_answer_records_the_request_that_it_opened(self):
        qid = self.no_request()
        self.requests.lost = ['context deadline exceeded']
        out = steps.publish_epic(self.flow)
        self.assertEqual((out['pr']['created'], out['skipped']), (True, None))
        self.left_open(out)
        self.finds_the_request(qid)

    def test_a_create_with_no_answer_and_no_second_look_keeps_the_journal(self):
        qid = self.no_request()
        self.requests.lost = ['context deadline exceeded']
        self.requests.list_errors = ['', 'HTTP 502: Bad Gateway']
        with self.assertRaisesRegex(flows.FlowError, 'context deadline exceeded'):
            steps.publish_epic(self.flow)
        self.assertTrue(self.final_journal().exists())
        self.finds_the_request(qid)
        self.assertFalse(self.final_journal().exists())

    def test_a_retry_with_no_tool_does_not_hide_an_interrupted_publish(self):
        qid = self.stopped_after_create(KeyboardInterrupt)
        end_tests.timer_answer(self.flow, qid)
        why = 'pushed only: install and log in to gh to open the pull request'
        with mock.patch.object(prhost, 'pr_tool', return_value=('github', why)):
            self.go(3)
        ask = self.record()['epic']['ask']
        self.assertEqual((ask['why'], flows.load_flow(self.flow)['state']),
                         ('epic-publish', 'active'))
        self.assertTrue(self.final_journal().exists())  # nobody looked for the request yet
        self.finds_the_request(ask['qid'])

    def test_a_create_with_no_answer_that_the_host_shows_late_keeps_the_journal(self):
        qid = self.no_request()
        self.requests.lost = ['Post "https://api.github.com/graphql": unexpected EOF\n'
                              'check your internet connection or https://githubstatus.com']
        real = self.requests.add

        def add_late(url, draft=False):
            real(url, draft)
            self.requests.rows[-1]['unlisted'] = True

        with mock.patch.object(self.requests, 'add', add_late), \
                self.assertRaisesRegex(flows.FlowError, prhost.NO_ANSWER):
            steps.publish_epic(self.flow)
        self.assertTrue(self.final_journal().exists())
        del self.requests.rows[-1]['unlisted']  # the host shows it now
        self.finds_the_request(qid)

    def test_a_create_command_that_a_signal_ended_keeps_the_journal(self):
        self.no_request()
        self.requests.lost = [(-9, '')]
        real = self.requests.add

        def add_late(url, draft=False):
            real(url, draft)
            self.requests.rows[-1]['unlisted'] = True

        with mock.patch.object(self.requests, 'add', add_late), \
                self.assertRaisesRegex(flows.FlowError, prhost.NO_ANSWER):
            steps.publish_epic(self.flow)
        self.assertTrue(self.final_journal().exists())

    def test_only_an_error_of_the_host_is_an_answer_to_the_create(self):
        url = 'https://github.com/o/r/pull/1'
        for code, out, answered in (
                (-9, '', False), (0, '', False), (0, 'Warning: no URL', False), (1, '', False),
                (None, common.TIMED_OUT, False), (None, 'No such file or directory: gh', True),
                (1, 'unexpected EOF\ncheck your internet connection', False),
                (1, 'read tcp 10.0.0.2:5151->140.82.121.6:443: wsarecv: An existing connection was '
                    'forcibly closed by the remote host.', False),
                (1, 'read tcp 10.0.0.2:5151->140.82.121.6:443: read: connection timed out', False),
                (1, 'http2: client connection lost', False),
                (1, 'unexpected end of JSON input', False),
                (1, 'dial tcp 140.82.121.6:443: connect: connection refused', True),
                (1, f"Post {'x' * 400}: HTTP 502: {'y' * 400}", False),
                (1, 'GraphQL: No commits between main and epic/x', True)):
            with self.subTest(code=code, out=out), \
                    mock.patch.object(common, 'run_quiet', return_value=(code, out)), \
                    mock.patch.object(prhost, 'repo_args', return_value=[]):
                skipped = prhost.create_pr('.', 'github', url, 'b', 'main', 't', 'x', False)[1]
                self.assertEqual(prhost.NO_ANSWER_RE.search(skipped) is None, answered)

    def test_a_refused_retry_keeps_the_journal_of_a_create_with_no_answer(self):
        qid = self.no_request()
        self.requests.lost = ['context deadline exceeded']
        real = self.requests.add

        def add_late(url, draft=False):
            real(url, draft)
            self.requests.rows[-1]['unlisted'] = True

        with mock.patch.object(self.requests, 'add', add_late), \
                self.assertRaisesRegex(flows.FlowError, prhost.NO_ANSWER):
            steps.publish_epic(self.flow)
        self.requests.refusals = ['GraphQL: A pull request already exists for o:epic/x.']
        with self.assertRaisesRegex(flows.FlowError, 'already exists'):
            steps.publish_epic(self.flow)
        self.assertTrue(self.final_journal().exists())
        del self.requests.rows[-1]['unlisted']  # the host shows it now
        end_tests.timer_answer(self.flow, qid)
        self.restart()
        self.is_complete()
        self.assertFalse(self.final_journal().exists())

    def test_a_damaged_journal_of_the_final_request_holds_the_question(self):
        self.no_request()
        for damaged in ({}, {'data': {}, 'started': 'yesterday'}):
            with self.subTest(journal=damaged):
                common.write_json(self.final_journal(), damaged)
                self.assertTrue(conductepicask.stopped_publish(
                    self.flow, {'tried': 2}, {'created': 3}))
        for damaged in ({}, {'kind': prhost.FINAL_KIND, 'data': None},
                        {'kind': prhost.FINAL_KIND, 'data': []},
                        {'kind': prhost.FINAL_KIND, 'done': True},
                        {'kind': prhost.FINAL_KIND, 'children': True},
                        {'kind': prhost.FINAL_KIND, 'children': [None]},
                        {'kind': prhost.FINAL_KIND, 'children': [{}]}):  # no create can use it
            with self.subTest(journal=damaged):
                common.write_json(self.final_journal(), damaged)
                journal.running_children(journal.ops_dir(flow=self.flow))  # `flow stop` reads it
                with self.assertRaisesRegex(flows.FlowError, 'cannot be read'):
                    steps.publish_epic(self.flow)

    def test_a_timer_answer_with_a_journal_that_cannot_be_read_does_not_finish(self):
        qid = self.no_request()
        self.final_journal().write_text('{', encoding='utf-8')
        end_tests.timer_answer(self.flow, qid)
        self.restart()
        self.go(3)
        self.assertEqual((flows.load_flow(self.flow)['state'], self.record()['epic']['ask']['why']),
                         ('active', 'epic-publish'))

    def final_journal(self):
        return journal.ops_dir(flow=self.flow) / f'{prhost.FINAL_KIND}.json'

    def test_a_publish_that_stopped_before_the_last_try_holds_no_question(self):
        folder = journal.ops_dir(flow=self.flow)
        with journal.op_lock(folder, prhost.FINAL_KIND):
            journal.begin(folder, prhost.FINAL_KIND)
        record = folder / f'{prhost.FINAL_KIND}.json'
        common.write_json(record, dict(common.read_json(record), started=1))
        saved = {'tried': 2}
        q = {'created': 3}
        self.assertFalse(conductepicask.stopped_publish(self.flow, saved, q))
        common.write_json(record, dict(common.read_json(record), data={'create_at': 4}))
        self.assertTrue(conductepicask.stopped_publish(self.flow, saved, q))

    def test_a_failed_check_after_the_publish_ends_the_question_and_starts_a_fix(self):
        self.published_by_hand()
        self.head_checks(run_check('FAILURE'))
        self.assertIsNone(self.go(3))
        self.assertEqual((len(self.decisions(CI)), self.open_questions()), (1, []))

    def test_the_answer_of_the_user_to_the_question_of_a_missing_request_counts(self):
        qid = self.published_by_hand()
        self.answer(conductprompt.find_question(self.flow, qid), conductasks.FINISH)
        self.is_done(self.settle())
        self.assertEqual(self.notes(conductepic.READY), [])  # no last look: the user ended it

    def test_a_kill_of_the_publish_leaves_the_conductor_its_work(self):
        def point(name):
            if name == 'design-publish.recorded':
                raise end_tests.Killed(name)

        with mock.patch.object(common, 'crash_point', point), \
                self.assertRaises(end_tests.Killed):
            steps.publish_epic(self.flow)
        info = flows.load_flow(self.flow)
        self.assertTrue(info['reopened'])  # before the proof: a later kill leaves it too
        self.assertEqual((info['epic']['proof'], flowdone.flow_finished(info)), ({}, False))
        self.restart()
        self.is_proven()
        self.assertEqual(len(self.requests.creates), 1)

    def test_a_publish_while_the_epic_question_is_open_does_not_end_the_flow(self):
        self.merge_on_host()
        self.merged(self.git.work({'late.txt': 'x\n'}), '3')
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        q = self.asks_for_parts()  # its text names `AP design publish` and a new request
        url = f'{Requests.GH}200'
        self.requests.add(url)
        self.requests.rows[-1]['base'] = self.branch
        out = steps.publish_epic(self.flow)
        self.assertEqual(out['pr']['url'], url)
        self.left_open(out)
        self.assertIsNone(self.step())
        self.assertEqual((self.flow_proof()[0], self.epic_ask()[1]['qid']), ('active', q['qid']))
        self.answer(q, TRY_AGAIN)
        self.head_checks(run_check('SUCCESS'))
        self.go(2)  # the answer, then the base merge
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual((self.flow_proof()[1]['url'], len(self.requests.creates)), (url, 1))


class Manual(unittest.TestCase):
    def test_the_manual_design_publish_can_close_and_the_conductor_passes_no_close(self):
        params = inspect.signature(steps.publish_epic).parameters
        self.assertIs(params['close'].default, True)  # it ends a flow with no conductor record
        self.assertEqual(list(inspect.signature(conductepic.open_request).parameters),
                         ['flow', 'info'])


if __name__ == '__main__':
    unittest.main()

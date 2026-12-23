"""A past decision whose record cannot be read: the read, its tries, the budget and the callers.

No test starts a process of the driver. The decision model is the fake launch of
test_autopilot_decision, and a caller runs in this process over the fixture of its own test file. A
restart of the conductor is a new call with the same state folder. A test hides the record
(`missing`), cuts it (`damaged`) or puts a folder in its place (`denied`: an access error on each
system).
"""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductend, conductepic, conductfix, conductor, conductprompt, conductrec, decide,
    decidebudget, decidecli, decidelost, decidestore, epicstory, flows, mirror, publish, readers,
    retry)
import test_autopilot_conductor_end as end_tests  # noqa: E402  (no test runs twice)
import test_autopilot_conductor_fail as fail_tests  # noqa: E402
import test_autopilot_conductor_fix as fix_tests  # noqa: E402
import test_autopilot_conductor_prompt as prompt_tests  # noqa: E402
import test_autopilot_decision as decisions  # noqa: E402
from test_autopilot_guard import own_sleep  # noqa: E402

CI, MERGE, FIXED, WAIT = conductfix.CI, conductfix.MERGE, conductfix.FIXED, conductfix.WAIT
LEGACY = ROOT / 'tests' / 'fixtures' / 'legacy_221' / 'state' / 'flows'


class Lost:
    """The helpers of a flow with one record that cannot be read."""

    def setUp(self):
        super().setUp()
        self.limits()
        patcher = own_sleep(readers, lambda seconds: None)  # `read_json` tries a bad file again
        patcher.start()
        self.addCleanup(patcher.stop)

    def limits(self, **values):
        autopilot_fence.limits(self, **{'decision_retry_delay': '0s', 'record_retry_delay': '0s',
                                        'fix_retries': 1, **values})

    def path(self, ref):
        flow, did = decide.parse_ref(ref)
        return decide.folder(flow, did) / 'decision.json'

    @contextlib.contextmanager
    def unreadable(self, ref, how='missing'):
        """The record of ref cannot be read in the block; then the same bytes are back."""
        path = self.path(ref)
        raw = path.read_bytes()
        path.unlink()
        if how == 'damaged':
            path.write_bytes(raw[:len(raw) // 2])
        elif how == 'denied':
            path.mkdir()
        try:
            yield path
        finally:
            if how == 'denied':
                path.rmdir()
            path.write_bytes(raw)

    def tries(self, ref):
        """The used tries of the record of ref, for each subject."""
        flow, did = decide.parse_ref(ref)
        found = common.read_json(common.flow_dir(flow) / 'retry.json', {}).get('entries') or {}
        return sum(len(entry['tries']) for entry in found.values()
                   if (entry['step'], entry['cause']) == ('record', did))


class ReadSafe(Lost, decisions.DecisionCase):
    """decidestore.read_safe and valid."""

    def test_each_failure_has_its_class_and_raises_nothing(self):
        rec = self.begin()
        self.assertEqual(decidestore.read_safe(self.flow, 'd1'),
                         (common.read_json(self.path(rec['ref'])), None))
        for how in ('missing', 'damaged', 'denied'):
            with self.subTest(how=how), self.unreadable(rec['ref'], how):
                self.assertEqual(decidestore.read_safe(self.flow, 'd1'), (None, how))
        self.assertEqual(decidestore.read_safe(self.flow, 'd9'), (None, 'missing'))

    def test_a_record_with_a_wrong_field_is_damaged(self):
        rec = self.begin()
        path = self.path(rec['ref'])
        good = common.read_json(path)
        for key, value in (('id', 'd2'), ('flow', 'other'), ('ref', 'other.d1'), ('event', 'x'),
                           ('event', []), ('state', None), ('subject', None), ('starts', {}),
                           ('starts', [None]), ('job', None)):
            with self.subTest(key=key, value=value):
                common.write_json(path, dict(good, **{key: value}))
                self.assertEqual(decidestore.read_safe(self.flow, 'd1'), (None, 'damaged'))
        common.write_json(path, [good])
        self.assertEqual(decidestore.read_safe(self.flow, 'd1'), (None, 'damaged'))

    def test_each_record_of_the_2_2_1_fixture_is_valid(self):
        found = sorted(LEGACY.glob('*/decisions/d*/decision.json'))
        self.assertGreater(len(found), 2)
        for path in found:
            with self.subTest(path=path.parent.name):
                rec = json.loads(path.read_text(encoding='utf-8'))
                self.assertTrue(decidestore.valid(rec, path.parents[2].name, path.parent.name))


class Advance(Lost, decisions.DecisionCase):
    """decide.advance: a failed read gives `unreadable`, and the retry rule counts its tries."""

    def later(self, seconds):
        return mock.patch.object(common, 'now', return_value=time.time() + seconds)

    def test_a_short_failure_gives_unreadable_and_the_next_pass_reads_again(self):
        rec = self.begin(subject={'session': 's1', 'prompt': 'p1', 'story': '2'})
        for number, how in enumerate(('missing', 'damaged', 'denied'), start=1):
            with self.subTest(how=how):
                with self.unreadable(rec['ref'], how):
                    view = self.advance(rec)
                self.assertEqual(view, {
                    'id': 'd1', 'ref': rec['ref'], 'flow': self.flow, 'event': None,
                    'subject': {}, 'story': '2', 'state': 'unreadable', 'outcome': None,
                    'qid': None, 'driver_question': None, 'session': rec['session'],
                    'problem': how, 'abandoned': None, 'starts': []})
                self.assertEqual(self.tries(rec['ref']), number)
                self.assertEqual(self.advance(rec)['state'], 'running')
        self.end(rec, result={'outcome': 'gave-up', 'summary': 'no answer'})
        with self.unreadable(rec['ref']):
            self.assertIsNone(self.advance(rec)['session'])  # its model ended
        self.assertEqual(len(self.launch.calls), 1)

    def test_a_pass_during_the_delay_counts_no_try_and_a_restart_counts_none_twice(self):
        self.limits(record_retry_delay='5m')
        rec = self.begin()
        with self.unreadable(rec['ref']):
            with mock.patch.object(common, 'log_decision', side_effect=KeyboardInterrupt), \
                    self.assertRaises(KeyboardInterrupt):  # a kill after the count
                self.advance(rec)
            for _ in range(3):
                self.assertEqual(self.advance(rec)['state'], 'unreadable')
            self.assertEqual(self.tries(rec['ref']), 1)
            with self.later(301):
                self.advance(rec)
                self.advance(rec)
            self.assertEqual(self.tries(rec['ref']), 2)

    def test_a_spent_entry_adds_no_try_and_a_new_limit_applies(self):
        self.limits(record_retries=1)
        rec = self.begin()
        with self.unreadable(rec['ref']):
            for _ in range(4):
                self.assertEqual(self.advance(rec)['state'], 'unreadable')
            self.assertEqual(self.tries(rec['ref']), 2)
            notes = [e['reason'] for e in self.flow_log('autopilot')
                     if 'cannot be read' in e['text']]
            self.assertEqual(notes, ['missing: try 1 of 2', 'missing: try 2 of 2'])
            self.limits(record_retries=2)
            self.advance(rec)
            self.assertEqual(self.tries(rec['ref']), 3)

    def test_a_try_that_did_not_end_fails_and_no_try_is_added(self):
        rec = self.begin()
        key = self.flow, 'record', 'flow', rec['id']
        retry.start(*key, 'read-1')
        self.assertEqual(retry.check(*key)['state'], 'trying')
        with self.unreadable(rec['ref']):
            self.advance(rec)
        found = retry.check(*key)
        self.assertEqual((found['state'], found['used']), ('ready', 1))

    def test_a_failed_second_read_in_the_lock_raises_nothing_and_frees_the_lock(self):
        rec = self.begin()
        path, real = self.path(rec['ref']), decide.record_lock
        raw = path.read_bytes()
        locked = []

        @contextlib.contextmanager
        def lock(flow, did, **how):
            with real(flow, did, **how):
                path.write_bytes(raw[:9])  # the first read was good
                yield

        def failed_read(*args):
            locked.append(path.with_name('decision.lock').exists())
            return real_view(*args)

        real_view = decidelost.failed_read
        with mock.patch.object(decide, 'record_lock', lock), \
                mock.patch.object(decidelost, 'failed_read', failed_read):
            view = self.advance(rec)
        self.assertEqual((view['state'], view['problem'], locked),
                         ('unreadable', 'damaged', [False]))
        self.assertEqual(self.tries(rec['ref']), 1)

    def test_a_flow_that_is_gone_gets_no_new_folder(self):
        view = decidelost.failed_read('flow-gone', 'd1', 'missing')
        self.assertEqual((view['state'], view['session']), ('unreadable', None))
        self.assertFalse(common.flow_dir('flow-gone').exists())

    def test_decide_wait_shows_the_failure_and_refuses_an_id_that_the_flow_never_had(self):
        rec, out = self.begin(), io.StringIO()
        with self.unreadable(rec['ref']), contextlib.redirect_stdout(out):
            decidecli.cmd_decide_wait(argparse.Namespace(decision=rec['ref'], timeout=0))
            with self.assertRaises(SystemExit):
                decidecli.cmd_decide_wait(argparse.Namespace(decision=f'{self.flow}.d9',
                                                             timeout=0))
        line, refused = [json.loads(text) for text in out.getvalue().splitlines()]
        self.assertEqual((line['state'], line['problem'], line['timed_out']),
                         ('unreadable', 'missing', True))
        self.assertIn('unknown decision', refused['error'])
        self.assertFalse(decide.folder(self.flow, 'd9').exists())


class Mirrored(Lost, decisions.DecisionCase):
    """With no try left, the state mirror gives the one record back while `flow.json` exists."""

    def setUp(self):
        super().setUp()
        self.limits(record_retries=1)
        self.fence = Path(self.tmp.name).resolve()  # it holds the repository of this test only
        patcher = mock.patch.dict(os.environ, {mirror.FENCE: str(self.fence)})
        patcher.start()
        self.addCleanup(patcher.stop)
        path = common.flow_dir(self.flow) / 'flow.json'
        common.write_json(path, common.read_json(path))  # written again: now the mirror takes it
        self.rec = self.begin()

    def restores(self):
        return [(e['kind'], e['reason']) for e in self.flow_log('autopilot') if e.get('restored')]

    def lose(self, how):
        """The record is lost for good; its bytes before the loss."""
        path = self.path(self.rec['ref'])
        raw = path.read_bytes()
        path.unlink()
        if how == 'damaged':
            path.write_bytes(raw[:len(raw) // 2])
        return raw

    def test_a_lost_record_comes_back_after_its_tries_and_the_same_decision_goes_on(self):
        path = self.path(self.rec['ref'])
        for how in ('missing', 'damaged'):
            with self.subTest(how=how):
                raw = self.lose(how)
                bad = path.read_bytes() if how == 'damaged' else None
                if how == 'missing':
                    self.assertEqual(self.advance(self.rec)['state'], 'unreadable')
                    self.assertEqual(self.restores(), [])  # a try is left
                view = self.advance(self.rec)
                self.assertEqual((view['state'], view['session']),
                                 ('running', self.rec['session']))
                self.assertEqual(json.loads(path.read_bytes())['starts'][0]['session'],
                                 json.loads(raw)['starts'][0]['session'])
                self.assertEqual(self.restores()[-1], (
                    'recovery', f'decisions/d1/decision.json was {how} in the state folder'))
                kept = path.with_name('decision.json.damaged')
                self.assertEqual(kept.read_bytes() if kept.exists() else None, bad)
        self.assertEqual((len(self.restores()), len(self.launch.calls)), (2, 1))
        self.end(self.rec, status='failed')
        self.assertEqual(len(self.advance(self.rec)['starts']), 2)  # today's path: a new start

    def test_an_access_error_replaces_no_file(self):
        with self.unreadable(self.rec['ref'], 'denied') as path:
            for _ in range(3):
                view = self.advance(self.rec)
                self.assertEqual((view['state'], view['problem']), ('unreadable', 'denied'))
            self.assertFalse(mirror.restore_record(self.flow, 'd1'))
            self.assertEqual((path.is_dir(), self.restores()), (True, []))
        self.assertEqual(self.advance(self.rec)['state'], 'running')

    def test_with_no_copy_in_the_mirror_the_decision_stays_unreadable(self):
        self.lose('missing')
        [copy] = self.fence.glob(f'**/{mirror.MIRROR_DIR}/flows/{self.flow}/decisions/d1/'
                                 'decision.json')
        copy.unlink()
        for _ in range(3):
            self.assertEqual(self.advance(self.rec)['state'], 'unreadable')
        self.assertEqual((self.restores(), self.path(self.rec['ref']).exists()), ([], False))

    def test_a_lost_folder_of_the_decision_gives_its_new_start_the_same_job(self):
        folder = decide.folder(self.flow, 'd1')
        job = Path(self.rec['job']).read_bytes()
        self.end(self.rec, status='failed')
        self.assertIn(self.fence, folder.resolve().parents)  # the folder of this test
        shutil.rmtree(folder)
        self.assertEqual(self.advance(self.rec)['state'], 'unreadable')
        view = self.advance(self.rec)
        self.assertEqual((view['state'], len(view['starts'])), ('running', 2))
        self.assertEqual(Path(self.rec['job']).read_bytes(), job)


class Budget(Lost, decisions.DecisionCase):
    """The story budget counts a decision whose record cannot be read."""

    def starts(self, story='2'):
        return decidebudget.story_starts(self.flow, story)

    def test_the_kept_number_counts_with_no_valid_record(self):
        rec = self.begin(subject={'session': 's1', 'prompt': 'p1', 'story': '2'})
        self.assertEqual(common.read_json(self.path(rec['ref']).with_name('starts.json')),
                         {'flow': self.flow, 'story': '2', 'subject': {'session': 's1'},
                          'starts': 1})
        for how in ('missing', 'damaged', 'denied'):
            with self.subTest(how=how), self.unreadable(rec['ref'], how):
                self.assertEqual((self.starts(), self.starts('3')), (1, 0))

    def test_a_decision_of_a_prompt_counts_for_the_story_of_its_session(self):
        self.make_session(self.flow, 's1', step='2')
        rec = self.begin(subject={'session': 's1', 'prompt': 'p1'})
        with self.unreadable(rec['ref']):
            self.assertEqual((self.starts(), self.starts(None)), (1, 0))

    def test_an_older_record_that_comes_back_never_lowers_the_number(self):
        rec = self.begin(subject={'session': 's1', 'prompt': 'p1', 'story': '2'})
        old = common.read_json(self.path(rec['ref']))
        self.end(rec)
        self.assertEqual(len(self.advance(rec)['starts']), 2)
        decide.save(old)
        self.assertEqual(self.starts(), 2)

    def test_with_neither_file_the_sessions_of_the_models_count_and_a_resume_does_not(self):
        rec = self.begin(subject={'session': 's1', 'prompt': 'p1', 'story': '2'})
        meta = self.meta(rec['session'])
        keys = ('kind', 'target', 'decision', 'story')
        self.make_session(self.flow, '20991231-235959-decide-beef', restore_from=rec['session'],
                          **{key: meta[key] for key in keys})
        self.path(rec['ref']).with_name('starts.json').unlink()
        with self.unreadable(rec['ref']):
            self.assertEqual((self.starts(), self.starts('3')), (1, 0))


class ClosedPrompt(Lost, prompt_tests.PromptCase):
    """conductprompt.catch_up: a closed prompt whose record cannot be read."""

    def catch_up(self):
        return conductprompt.catch_up(self.flow, self.record(), kind=self.KIND)

    def test_the_read_gets_its_tries_and_the_decision_ends_when_the_record_is_back(self):
        w = self.ask()
        ref = self.handle()['ref']
        with self.unreadable(ref):
            self.assertEqual(self.handle()['state'], 'unreadable')  # the open prompt waits
            common.atomic_write(self.sdir / 'inbox' / '1.json', json.dumps(
                {'send': '1\n', 'summary': 'SQLite', 'by': 'user', 'prompt_id': w['id']}))
            self.sup.process_inbox()  # the prompt is closed
            self.assertEqual(self.catch_up(), [])
            self.assertEqual(self.tries(ref), 2)
        self.end(self.decision(ref), result={'outcome': 'gave-up', 'summary': 'no answer'})
        self.catch_up()
        rec = self.decision(ref)
        self.assertEqual((rec['state'], rec['abandoned'], len(self.launch.calls)),
                         ('settled', True, 1))


class FixCycle(Lost, fix_tests.FixCase):
    """conductfix: no verified commit is lost, and none is taken from flow.json."""

    def test_the_checked_commit_is_unknown_while_the_record_cannot_be_read(self):
        self.assertEqual(conductfix.checked(self.flow, '1', self.story('1')),
                         ('sha-1', fix_tests.PR))  # no decision: the published commit
        ref = self.first()
        for how in ('missing', 'damaged', 'denied'):
            with self.subTest(how=how), self.unreadable(ref, how):
                self.assertIsNone(conductfix.checked(self.flow, '1', self.story('1')))

    def test_a_fix_with_no_place_for_its_commit_waits_and_writes_nothing(self):
        self.gives_up(self.first(), fix_tests.RETRY)
        ref = self.cycle()['refs'][-1]
        self.checks = {'result': 'passed'}  # the user fixed the cause: the retry check is good
        view, attempt = decide.advance(ref), mock.Mock()
        with self.unreadable(ref, 'damaged') as path:
            raw = path.read_bytes()
            self.assertFalse(conductfix.keep_sha(view))
            self.assertEqual(conductfix.gave_up(self.conductor, '1', CI, view, attempt), WAIT)
            self.assertEqual(path.read_bytes(), raw)
        attempt.assert_not_called()
        self.assertEqual(self.handle(), FIXED)
        self.assertEqual(conductfix.checked(self.flow, '1', self.story('1')),
                         ('sha-1', fix_tests.PR))

    def test_a_cause_that_is_gone_waits_for_the_record(self):
        ref = self.first(MERGE)
        with self.unreadable(ref):
            self.assertEqual(self.handle(MERGE, gone=lambda: True), WAIT)
        self.assertEqual(self.cycle(MERGE)['refs'], [ref])

    def test_a_story_that_leaves_its_stages_waits_since_a_model_can_still_run(self):
        ref = self.first()
        with self.unreadable(ref):
            self.assertFalse(conductfix.settled(self.flow, '1', self.story('1'), 'gone', stop=True))
        self.assertTrue(conductfix.settled(self.flow, '1', self.story('1'), 'gone', stop=True))

    def test_the_epic_gate_changes_nothing_with_no_checked_commit(self):
        story, info = self.story(epicstory.EPIC_ID), flows.load_flow(self.flow)
        with mock.patch.object(conductfix, 'checked', return_value=None), \
                mock.patch.object(conductrec, 'update_story') as write, \
                mock.patch.object(conductepic, 'stage') as line:
            self.assertIsNone(conductepic.fixed(self.flow, CI, story, info))
            self.assertIsNone(conductepic.later(self.flow, CI, story, info))
        write.assert_not_called()
        line.assert_not_called()


class EndStages(Lost, end_tests.EndCase):
    """conductend: a fix whose record cannot be read merges no commit."""

    def test_the_story_stays_in_ci_until_the_record_is_back(self):
        self.to_ci()
        self.checks_fail()
        self.advance()
        ref = self.cycle_ref()
        with decide.in_folder(self.worktree('1')):  # the model fixes the test and publishes it
            publish.publish_run(mock.Mock(step='1', session=self.story()['run_session']))
        self.checks_pass()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.assertEqual(decide.advance(ref)['outcome'], 'fixed')
        before = self.story()
        real = conductfix.handle

        def handle(*args):  # the record goes after `handle` read it, and before `checked`
            out = real(*args)
            self.path(ref).rename(self.path(ref).with_name('kept'))
            return out
        with mock.patch.object(conductfix, 'handle', handle):
            self.assertIsNone(self.advance())
        self.assertIsNone(self.advance())  # it cannot be read at all now
        self.assertEqual((self.stage(), self.story(), self.merges), ('ci', before, []))
        self.path(ref).with_name('kept').rename(self.path(ref))
        self.advance()
        self.assertEqual(self.stage(), 'merge')
        self.advance()
        self.assertEqual((len(self.merges), self.states()['1']), (1, 'done'))

    def cycle_ref(self):
        return conductfix.entry_of(self.story(), conductend.CI)['refs'][-1]


class OtherStories(Lost, fail_tests.FailCase):
    """One decision that cannot be read holds its own story only."""

    def test_another_story_goes_on_in_the_same_pass_also_after_a_restart(self):
        run = self.fail_run('1')
        self.advance()
        [ref] = self.refs(run)
        with self.unreadable(ref, 'damaged'):
            self.end_plan('3')
            self.assertIsNone(self.advance())  # the plan check of story 3
            self.conductor = conductor.Conductor(self.flow, 'test')
            self.addCleanup(self.conductor.leases.close)
            self.assertIsNone(self.advance())
            self.assertEqual(self.states()['3'], 'running')
            self.assertEqual((self.refs(run), self.story('1')['run_session']), ([ref], run))
            self.assertEqual(self.tries(ref), 2)
        self.assertIsNone(self.advance())
        self.assertEqual(decide.advance(ref)['state'], 'running')  # the same decision goes on
        self.assertEqual(len(self.run_failed()), 1)


if __name__ == '__main__':
    unittest.main()

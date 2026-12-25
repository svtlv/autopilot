"""A past decision whose record cannot be read: the read, its tries, the budget, the callers and the
one recovery of a record that is lost.

No test starts a process of the driver. The decision model is the fake launch of
test_autopilot_decision, and a caller runs in this process over the fixture of its own test file. A
restart of the conductor is a new call with the same state folder. A test hides the record
(`missing`), cuts it (`damaged`) or puts a folder in its place (`denied`: an access error on each
system).

`WholePath` has the cases of "Done when" of Story 2: full passes of the conductor process, from the
failed read to what the story does after it, beside a story that goes on.
"""
import argparse
import contextlib
import functools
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
    common, conductend, conductepic, conductfix, conductor, conductprogress, conductprompt,
    conductrec, control, decide, decidebudget, decidecheck, decidecli, decidejob, decidelaunch,
    decidelost, decidestore, epicstory, flows, guard, mirror, procinfo, publish, questions, readers,
    remotes, retry, sessionlaunch, sessions, sessionstop, watch, watchdog)
import autopilot_epicgit  # noqa: E402
import test_autopilot_conductor as conductor_tests  # noqa: E402  (no test runs twice)
import test_autopilot_conductor_end as end_tests  # noqa: E402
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
        self.stops, self.stop_fails = [], False
        for patcher in (own_sleep(readers, lambda seconds: None),  # `read_json` tries a file again
                        # a session of the fixture has the pid of this process: no real stop
                        mock.patch.object(control, 'stop_session', self.stop_session)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def stop_session(self, sdir, **_):
        """A fake `control.stop_session`: the session ends, or the stop fails."""
        if self.stop_fails:
            raise flows.FlowError('another command moves the session now')
        path = Path(sdir) / 'state.json'
        if path.exists():  # the real stop of a session that is gone writes no state
            common.write_json(path, dict(common.read_json(path), status='stopped'))
        self.stops.append(Path(sdir).name)
        return {'ok': True, 'session': Path(sdir).name, 'status': 'stopped'}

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

    def lose(self, ref, *others):
        """The record of ref, and the other files of its folder, are gone for good. The next failed
        read is the last one, so the recovery comes at once."""
        self.limits(record_retries=0)
        for name in ('decision.json', *others):
            self.path(ref).with_name(name).unlink()

    def lose_record(self, ref, how):
        """The record of ref is lost for good; its bytes before the loss."""
        path = self.path(ref)
        raw = path.read_bytes()
        path.unlink()
        if how == 'damaged':
            path.write_bytes(raw[:len(raw) // 2])
        return raw

    def mirror_on(self):
        """The state mirror takes the flow of this test from now on."""
        self.fence = Path(self.tmp.name).resolve()  # it holds the repository of this test only
        patcher = mock.patch.dict(os.environ, {mirror.FENCE: str(self.fence)})
        patcher.start()
        self.addCleanup(patcher.stop)
        path = common.flow_dir(self.flow) / 'flow.json'
        common.write_json(path, common.read_json(path))  # written again: now the mirror takes it

    def restores(self):
        return [(e['kind'], e['reason']) for e in self.flow_log('autopilot') if e.get('restored')]

    def restart_conductor(self):
        self.conductor.leases.close()
        self.conductor = conductor.Conductor(self.flow, 'watchdog')
        self.addCleanup(self.conductor.leases.close)

    def pointer(self, ref):
        return decidelaunch.pointer(*decide.parse_ref(ref))

    def lost_problems(self, ref):
        """[(state, action)] of the newest note of each problem of the lost decision ref."""
        flow, did = decide.parse_ref(ref)
        return [(note['state'], note['action']) for note in retry.problems(flow).values()
                if (note['class'], note['cause']) == ('decision', did)]

    def access_problems(self):
        """[(state, action)] of each problem of a folder with no access."""
        return [(note['state'], note['action']) for note in retry.problems(self.flow).values()
                if note['class'] == 'record']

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
                           ('starts', [None]), ('starts', [{}]), ('starts', [{'session': None}]),
                           ('starts', [{'session': 1}]), ('subject', {}), ('folder', None),
                           ('command', None), ('job', None),
                           ('subject', {'session': ['s1'], 'prompt': 'p1'}),
                           ('subject', {'session': '../s1', 'prompt': 'p1'}),
                           ('subject', {'session': 's1', 'prompt': 'p1', 'story': 2})):
            with self.subTest(key=key, value=value):
                common.write_json(path, dict(good, **{key: value}))
                self.assertEqual(decidestore.read_safe(self.flow, 'd1'), (None, 'damaged'))
        common.write_json(path, [good])
        self.assertEqual(decidestore.read_safe(self.flow, 'd1'), (None, 'damaged'))

    def test_a_session_that_is_no_id_stops_no_count_and_starts_no_decision(self):
        rec = self.begin()
        starts = self.path(rec['ref']).with_name('starts.json')
        common.write_json(starts, dict(common.read_json(starts), subject={'session': ['s1']}))
        with self.unreadable(rec['ref']):
            self.assertEqual(decidebudget.story_starts(self.flow, None), 1)
        with self.assertRaises(decidestore.DecisionError):
            decide.subject_of('design-prompt', {'session': '../s1', 'prompt': 'p1'})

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
        self.limits(record_retries=1)
        rec = self.begin(subject={'session': 's1', 'prompt': 'p1', 'story': '2'})
        for how in ('missing', 'damaged', 'denied'):  # not in a row: they never spend the tries
            with self.subTest(how=how):
                with self.unreadable(rec['ref'], how):
                    view = self.advance(rec)
                self.assertEqual(view, {
                    'id': 'd1', 'ref': rec['ref'], 'flow': self.flow, 'event': None,
                    'subject': {}, 'story': '2', 'state': 'unreadable', 'outcome': None,
                    'qid': None, 'driver_question': None, 'session': rec['session'],
                    'problem': how, 'abandoned': None, 'starts': []})
                self.assertEqual(self.tries(rec['ref']), 1)
                self.assertEqual(self.advance(rec)['state'], 'running')
                self.assertEqual(self.tries(rec['ref']), 0)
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
        with self.unreadable(rec['ref']), mock.patch.object(  # the recovery has its own tests
                decidelost, 'recover', lambda rec, *_: decidelost.view(rec, 'unreadable')):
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

    def test_a_folder_with_no_access_gives_the_owner_one_problem_until_it_is_back(self):
        self.limits(record_retries=0)
        rec = self.begin()
        action = f"restore the access to {decide.folder(self.flow, 'd1')}"
        with self.unreadable(rec['ref'], 'denied'), \
                mock.patch.object(decidestore, 'record_lock', side_effect=PermissionError):
            for _ in range(2):
                view = self.advance(rec)
                self.assertEqual((view['state'], view['problem']), ('unreadable', 'PermissionError'))
            self.assertEqual(self.access_problems(), [('open', action)])
        self.assertEqual(self.advance(rec)['state'], 'running')
        self.assertEqual(self.access_problems(), [('solved', action)])
        self.assertEqual([e['text'] for e in self.flow_log('autopilot')
                          if e['text'].startswith('problem ')],
                         [f'problem {state}: record:flow:d1' for state in ('open', 'solved')])

    def test_a_busy_lock_in_the_recovery_is_no_problem_of_the_owner(self):
        self.limits(record_retries=0)
        rec = self.begin()
        with self.unreadable(rec['ref'], 'denied'), \
                mock.patch.object(decidestore, 'record_lock', side_effect=common.LockTimeout):
            self.assertEqual(self.advance(rec)['state'], 'unreadable')
        self.assertEqual(self.access_problems(), [])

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
        self.mirror_on()
        self.rec = self.begin()

    def test_a_lost_record_comes_back_after_its_tries_and_the_same_decision_goes_on(self):
        path = self.path(self.rec['ref'])
        for how in ('missing', 'damaged'):
            with self.subTest(how=how):
                raw = self.lose_record(self.rec['ref'], how)
                bad = path.read_bytes() if how == 'damaged' else None
                before = len(self.restores())
                self.assertEqual(self.advance(self.rec)['state'], 'unreadable')
                self.assertEqual(len(self.restores()), before)  # a try is left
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

    def lose_model(self, rec):
        """The supervisor of the model is gone, and the session is no young one."""
        sdir = self.folder(rec['session'])
        meta, st = (common.read_json(sdir / name) for name in ('session.json', 'state.json'))
        meta.update(created=meta['created'] - watchdog.START_GRACE_S,
                    start_branch=guard.current_branch(guard.run_folder(meta)))
        common.write_json(sdir / 'session.json', meta)
        common.write_json(sdir / 'state.json', dict(st, pid=decisions.dead_pid()))
        guard.start(sdir, meta)

    def watch(self, rec):
        """What one check of the watchdog does with the model; its resume child is a call here."""
        def child(session, env):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as end:
                control.cmd_resume(argparse.Namespace(session=session, by=guard.WATCHDOG))
            return end.exception.code, out.getvalue()
        everyone = watchdog.load_sessions()
        with mock.patch.object(watchdog, 'resume_child', child):
            return watchdog.check_session(everyone[rec['session']], everyone, common.now())

    def test_a_lost_model_gets_its_restart_when_its_record_is_back(self):
        """A power loss can stop the supervisor and damage the record at the same time."""
        self.lose_model(self.rec)
        sdir, meta = self.folder(self.rec['session']), self.meta(self.rec['session'])
        for how in ('denied', 'damaged'):
            with self.subTest(how=how):
                with self.unreadable(self.rec['ref'], how) if how == 'denied' \
                        else contextlib.nullcontext(self.lose_record(self.rec['ref'], how)):
                    found = self.watch(self.rec)
                    self.assertEqual((found.action, found.work), (watchdog.RETRY, True))
                    self.assertIn('cannot be read now', found.reason)
                    with self.assertRaises(common.LockTimeout):  # an account switch waits too
                        control.check_resume(sdir, meta)
                for _ in range(2):  # the second read asks the mirror
                    view = self.advance(self.rec)
                self.assertEqual((view['state'], view['session']), ('lost', self.rec['session']))
                everyone = watchdog.load_sessions()
                self.assertEqual(watchdog.decide(everyone[self.rec['session']], everyone,
                                                 common.now()).action, watchdog.RESTART)
                control.check_resume(sdir, meta)

    def test_an_access_error_replaces_no_file(self):
        self.limits(record_retries=3)
        with self.unreadable(self.rec['ref'], 'denied') as path:
            for _ in range(3):
                view = self.advance(self.rec)
                self.assertEqual((view['state'], view['problem']), ('unreadable', 'denied'))
            self.assertFalse(mirror.restore_record(self.flow, 'd1'))
            self.assertEqual((path.is_dir(), self.restores()), (True, []))
        self.assertEqual(self.advance(self.rec)['state'], 'running')

    def test_with_no_copy_in_the_mirror_the_recovery_comes(self):
        self.lose_record(self.rec['ref'], 'missing')
        [copy] = self.fence.glob(f'**/{mirror.MIRROR_DIR}/flows/{self.flow}/decisions/d1/'
                                 'decision.json')
        copy.unlink()
        self.assertEqual(self.advance(self.rec)['state'], 'unreadable')
        self.assertEqual(self.advance(self.rec)['state'], 'unrecovered')  # it has no real session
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

    def test_the_id_of_a_lost_folder_goes_to_no_other_decision(self):
        folder = decide.folder(self.flow, 'd1')
        self.assertIn(self.fence, folder.resolve().parents)  # the folder of this test
        for lost in (folder, folder.parent):  # one decision, then all of them
            shutil.rmtree(lost)
            (common.flow_dir(self.flow) / 'decisions.jsonl').unlink()  # the mirror has it
            other = self.begin('merge-conflict', {'story': '2'})  # during the wait for the record
            self.assertEqual(self.advance(self.rec)['state'], 'unreadable')
            view = self.advance(self.rec)
            self.assertEqual((view['ref'], view['event'], view['state']),
                             (self.rec['ref'], 'plan-prompt', 'running'))
        self.assertEqual(other['id'], 'd3')

    def test_a_lost_folder_gives_the_result_back_so_no_second_model_starts(self):
        folder = decide.folder(self.flow, 'd1')
        self.end(self.rec, result={'outcome': 'answered', 'summary': 'fixed the test'})
        with mock.patch.object(decidecheck, 'check', return_value=(False, 'pending')), \
                mock.patch.object(decide.ciwait, 'POLL_S', 0):
            self.assertEqual(self.advance(self.rec)['state'], 'checking')
            self.assertIn(self.fence, folder.resolve().parents)  # the folder of this test
            shutil.rmtree(folder)
            self.assertEqual(self.advance(self.rec)['state'], 'unreadable')
            view = self.advance(self.rec)
        self.assertEqual((view['state'], len(view['starts']), len(self.launch.calls)),
                         ('checking', 1, 1))

    def test_a_lost_pointer_comes_back_and_the_old_record_stays_inactive(self):
        self.make_session(self.flow, 's1', status='waiting')
        path = self.folder('s1') / 'state.json'
        common.write_json(path, dict(common.read_json(path), waiting={'id': 'p1'}))
        rec = self.begin(subject={'session': 's1', 'prompt': 'p1'})
        raw = self.path(rec['ref']).read_bytes()
        with mock.patch.object(mirror, 'restore_record', return_value=False):  # no valid copy
            self.lose(rec['ref'])
            new = self.advance(rec)
        self.assertEqual((new['id'], new['recovery']), ('d3', rec['ref']))
        self.path(rec['ref']).write_bytes(raw)
        self.path(rec['ref']).with_name('replaced.json').unlink()
        with self.assertRaisesRegex(flows.FlowError, 'replaces that decision'):
            control.check_resume(self.folder(rec['session']), self.meta(rec['session']))
        self.assertEqual(self.pointer(rec['ref'])['ref'], new['ref'])
        decide.repair_flow(self.flow)
        self.assertEqual((self.advance(rec)['ref'], len(self.launch.calls)), (new['ref'], 3))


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


    def test_with_neither_file_a_decision_of_a_prompt_still_counts_for_its_story(self):
        self.make_session(self.flow, 's1', step='2')
        rec = self.begin(subject={'session': 's1', 'prompt': 'p1'})
        self.path(rec['ref']).with_name('starts.json').unlink()
        with self.unreadable(rec['ref']):
            self.assertEqual((self.starts(), self.starts(None)), (1, 0))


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

    def lose_session(self, *names):
        for name in names:
            (self.sdir / name).unlink()

    def test_a_session_state_that_is_lost_is_no_closed_prompt(self):
        """The decision keeps its retry: `abandoned` would stay after the state is back."""
        self.limits(decision_retries=1)
        self.ask()
        ref = self.handle()['ref']
        raw = (self.sdir / 'state.json').read_bytes()
        self.lose_session('state.json')  # the state mirror is off: nobody knows the prompt now
        self.assertEqual(self.catch_up(), [])
        self.assertIsNone(self.decision(ref).get('abandoned'))
        (self.sdir / 'state.json').write_bytes(raw)
        self.mirror_on()
        self.sup.save()  # written again: now the mirror takes the session
        for names in (('state.json',), ('session.json', 'state.json')):
            with self.subTest(lost=names):
                self.lose_session(*names)
                self.assertEqual(self.catch_up(), [])
                self.assertEqual(self.waiting()['id'], 1)  # the mirror gave it back
                self.assertIsNone(self.decision(ref).get('abandoned'))
        self.end(self.decision(ref), result={'outcome': 'gave-up', 'summary': 'no answer'})
        self.assertEqual((self.handle()['state'], len(self.launch.calls)), ('running', 2))

    def test_a_waiting_state_with_no_prompt_is_no_closed_prompt(self):
        self.ask()
        ref = self.handle()['ref']
        path = self.sdir / 'state.json'
        good = common.read_json(path)
        for waiting in (None, {}, 'a prompt'):
            with self.subTest(waiting=waiting):
                common.write_json(path, dict(good, waiting=waiting))
                self.assertEqual(self.catch_up(), [])
                rec = self.decision(ref)
                self.assertIsNone(rec.get('abandoned'))
                self.assertEqual(decidecheck.check(rec, {'outcome': 'answered'}),
                                 (False, 'unreadable'))

    def test_a_session_that_is_gone_for_good_abandons_its_decision(self):
        self.ask()
        ref = self.handle()['ref']
        self.lose_session('session.json', 'state.json')
        self.catch_up()
        self.assertTrue(self.decision(ref)['abandoned'])

    @unittest.skipIf(os.name == 'nt' or not os.geteuid(), 'chmod does not take the access away')
    def test_a_folder_with_no_access_does_not_end_the_conductor(self):
        self.limits(record_retries=0)
        w = self.ask()
        ref = self.handle()['ref']
        common.atomic_write(self.sdir / 'inbox' / '1.json', json.dumps(
            {'send': '1\n', 'summary': 'SQLite', 'by': 'user', 'prompt_id': w['id']}))
        self.sup.process_inbox()
        folder = self.path(ref).parent
        folder.chmod(0)
        try:
            for _ in range(2):
                self.assertEqual(self.catch_up(), [])
        finally:
            folder.chmod(0o755)
        self.assertEqual([state for state, _ in self.access_problems()], ['open'])
        self.catch_up()
        self.assertEqual([state for state, _ in self.access_problems()], ['solved'])


class RecoverPrompt(Lost, prompt_tests.PromptCase):
    """The recovery of a decision of a prompt whose record never comes back."""

    def setUp(self):
        super().setUp()
        self.prompt = self.ask()
        self.ref = self.handle()['ref']
        self.old = self.decision(self.ref)['session']

    def advance(self, **kw):
        return decide.advance(self.ref, **kw)

    def close_prompt(self):
        common.atomic_write(self.sdir / 'inbox' / '1.json', json.dumps(
            {'send': '1\n', 'summary': 'SQLite', 'by': 'user', 'prompt_id': self.prompt['id']}))
        self.sup.process_inbox()

    def assert_ended(self, state, action):
        """The recovery ended with no new decision: one problem, no old model, and no second one."""
        for _ in range(2):  # the second one is a restart
            self.assertEqual(self.advance()['state'], state)
        self.assertEqual((self.decision_refs(), len(self.launch.calls)), (['d1'], 1))
        [(kept, shown)] = self.lost_problems(self.ref)
        self.assertEqual(kept, 'solved' if state == 'closed' else 'open')
        self.assertEqual(shown, action)
        self.assertNotEqual(common.read_json(self.folder(self.old) / 'state.json')['status'],
                            'running')

    def lose_state(self, age=sessionlaunch.REGISTER_WAIT_S + 1):
        """Nobody knows the state of the old model, which started age seconds ago; its metadata."""
        path = self.folder(self.old) / 'session.json'
        meta = dict(common.read_json(path), created=common.now() - age)
        common.write_json(path, meta)
        path.with_name('state.json').unlink()
        return meta

    def test_an_old_model_with_no_state_is_not_taken_as_stopped(self):
        self.lose(self.ref)
        meta = self.lose_state()
        runner = [(77, f"{meta['argv'][0]} -p Read {meta['job']}")]
        with mock.patch.object(procinfo, 'process_list', return_value=runner):
            view = self.advance()
        self.assertEqual((view['state'], view['session']), ('unrecovered', self.old))
        self.assertEqual(self.lost_problems(self.ref), [('open', f'AP stop {self.old}')])
        self.assertEqual((self.decision_refs(), len(self.launch.calls)), (['d1'], 1))

    def test_an_old_model_with_no_state_and_no_process_ended(self):
        self.lose(self.ref)
        self.lose_state()
        with mock.patch.object(procinfo, 'process_list', return_value=[(1, 'init')]):
            self.assertEqual(self.advance()['id'], 'd2')
        self.assertEqual((self.stops, len(self.launch.calls)), ([], 2))

    def test_a_session_with_no_state_ended_only_when_no_process_of_it_can_run(self):
        meta = self.lose_state()
        young = self.folder(self.old) / 'session.json'
        supervisor = f'python3 autopilot.py _supervise {self.folder(self.old)}'
        for name, processes in (
                ('no process list', None), ('its supervisor', [(7, supervisor)]),
                ('its runner', [(7, f"{meta['argv'][0]} -p Read {meta['job']}")])):
            with self.subTest(name), self.assertRaises(flows.FlowError), \
                    mock.patch.object(procinfo, 'process_list', return_value=processes):
                sessionstop.stop(self.old, 'test')
        with mock.patch.object(procinfo, 'process_list',
                               return_value=[(7, f'tail -f {self.folder(self.old)}/output.log')]):
            self.assertEqual(sessionstop.stop(self.old, 'test'), sessionstop.ENDED)
            common.write_json(young, dict(meta, created=common.now()))
            with self.assertRaises(flows.FlowError):  # its supervisor can still register
                sessionstop.stop(self.old, 'test')

    def test_a_prompt_session_with_no_state_closes_no_prompt(self):
        rec = self.decision(self.ref)
        self.lose(self.ref)
        path = self.sdir / 'state.json'
        raw = path.read_bytes()
        path.unlink()
        self.assertEqual(decidecheck.check(rec, {'outcome': 'answered'}), (False, 'unreadable'))
        for _ in range(2):
            self.assertEqual(self.advance()['state'], 'unreadable')
        self.assertEqual(self.lost_problems(self.ref), [])
        path.write_bytes(raw)
        self.assertEqual(self.advance()['state'], 'running')

    def test_a_lost_record_waits_on_a_waiting_state_with_no_prompt(self):
        self.lose(self.ref)
        path = self.sdir / 'state.json'
        good = common.read_json(path)
        for waiting in (None, 'a prompt'):
            with self.subTest(waiting=waiting):
                common.write_json(path, dict(good, waiting=waiting))
                self.assertEqual(self.advance()['state'], 'unreadable')
        self.assertEqual((self.lost_problems(self.ref), len(self.launch.calls)), ([], 1))

    def test_the_stop_checks_the_state_that_it_reads(self):
        """A read that fails after the stop is unknown, also when a later read works."""
        live = {'status': 'running', 'child_pid': os.getpid()}
        with mock.patch.object(sessions, 'read_state',
                               side_effect=[live, None, {'status': 'stopped'}]), \
                self.assertRaises(flows.FlowError):
            sessionstop.stop(self.old, 'test')

    def test_an_open_prompt_starts_one_new_decision_that_counts_as_a_start(self):
        text = decidejob.parse_job(Path(self.decision(self.ref)['job']).read_text('utf-8'))['text']
        self.lose(self.ref)
        for _ in range(2):  # the second one is a restart of the conductor
            out = self.handle()
            self.assertEqual((out['did'], out['ref'], out['state']),
                             ('decision', self.ref, 'running'))
        new = self.advance()
        self.assertEqual((new['id'], new['event'], new['recovery'], self.decision_refs()),
                         ('d2', 'design-prompt', self.ref, ['d1', 'd2']))
        self.assertIn(text, Path(new['job']).read_text('utf-8'))
        self.assertEqual((self.stops, len(self.launch.calls)), ([self.old], 2))
        self.assertEqual(decidebudget.story_starts(self.flow, None), 2)
        self.assertEqual(self.lost_problems(self.ref), [])
        # only the lost decision leads to it: another one with the same event and subject does not
        find = functools.partial(conductprompt.find_decision, self.flow, prompt_tests.SID, self.prompt)
        self.assertEqual((find(), find(after='d1')), (self.ref, None))
        self.end(new, result={'outcome': 'gave-up', 'summary': 'no answer'})
        for _ in range(2):
            new = self.advance()
            self.end(new, result={'outcome': 'gave-up', 'summary': 'no answer'})
        self.assertEqual((new['state'], new['ref'], self.driver_questions()),
                         ('unrecovered', f'{self.flow}.d2', []))
        self.assertEqual(self.lost_problems(self.ref),
                         [('open', f'AP question list --flow {self.flow}')])

    def test_a_closed_prompt_writes_one_problem_and_starts_no_model(self):
        self.close_prompt()
        self.lose(self.ref)
        for _ in range(2):
            self.assertEqual(conductprompt.catch_up(self.flow, self.record(), kind=self.KIND), [])
        self.assert_ended('closed', None)

    def test_a_prompt_that_the_real_state_shows_closed_needs_no_decision(self):
        self.close_prompt()
        self.lose(self.ref)
        self.assert_ended('closed', None)

    def test_a_lost_job_gives_the_source_to_the_open_prompt(self):
        self.lose(self.ref, 'job.md')
        self.assertEqual(self.handle()['state'], 'running')
        self.assertIn('Which store should the cache use?',
                      Path(self.advance()['job']).read_text('utf-8'))

    def test_no_job_and_no_open_prompt_is_no_source(self):
        self.lose(self.ref, 'job.md')
        self.assert_ended('unrecovered', f'AP question list --flow {self.flow}')

    def test_a_session_that_is_gone_is_a_source_that_is_gone(self):
        self.lose(self.ref)
        (self.sdir / 'session.json').unlink()
        self.assert_ended('unrecovered', f'AP question list --flow {self.flow}')

    def test_an_answer_in_the_inbox_starts_no_model(self):
        self.lose(self.ref)
        common.write_json(self.sdir / 'answered.json', {'prompt_id': self.prompt['id']})
        for _ in range(2):
            view = self.advance()
            self.assertEqual((view['state'], view['problem']), ('unreadable', 'answer'))
        self.close_prompt()
        self.assert_ended('closed', None)

    def test_a_kill_after_the_new_start_starts_no_second_one_also_with_no_start_left(self):
        self.lose(self.ref)
        self.limits(record_retries=0, story_decision_starts=2)
        real = decidestore.save_pointer

        def killed(flow, did, data):
            if data['state'] == 'replaced':
                raise KeyboardInterrupt
            real(flow, did, data)
        with mock.patch.object(decidestore, 'save_pointer', killed), \
                self.assertRaises(KeyboardInterrupt):
            self.advance()
        self.assertEqual(self.pointer(self.ref)['state'], 'pending')
        with self.assertRaisesRegex(flows.FlowError, 'record of its decision was lost'):
            control.check_resume(self.folder(self.old), self.meta(self.old))
        self.assertEqual((self.advance()['id'], self.pointer(self.ref)['state']), ('d2', 'replaced'))
        self.assertEqual(len(self.launch.calls), 2)

    def test_a_kill_before_the_first_start_of_the_new_decision_starts_it_later(self):
        self.lose(self.ref)
        self.limits(record_retries=0, story_decision_starts=2)
        with mock.patch.object(decide, 'first_start', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.advance()
        self.assertEqual((self.decision_refs(), len(self.launch.calls)), (['d1', 'd2'], 1))
        for _ in range(2):
            view = self.advance()
            self.assertEqual((view['id'], view['state'], view['recovery'], len(view['starts'])),
                             ('d2', 'running', self.ref, 1))
        self.assertEqual((self.decision_refs(), len(self.launch.calls)), (['d1', 'd2'], 2))
        self.assertEqual(self.lost_problems(self.ref), [])

    def test_a_kill_before_the_closed_pointer_writes_the_problem_once(self):
        self.close_prompt()
        self.lose(self.ref)
        real = decidestore.save_pointer

        def killed(flow, did, data):
            if data['state'] == 'closed':
                raise KeyboardInterrupt
            real(flow, did, data)
        with mock.patch.object(decidestore, 'save_pointer', killed), \
                self.assertRaises(KeyboardInterrupt):
            self.advance()
        self.assert_ended('closed', None)
        [note] = retry.problems(self.flow).values()
        self.assertEqual(note['number'], 2)  # open, then solved

    def waits(self, problem):
        """This pass starts no model."""
        view = self.advance()
        self.assertEqual((view['state'], view['problem'], self.decision_refs()),
                         ('unreadable', problem, ['d1']))

    def test_no_new_model_starts_beside_an_old_one_or_its_open_question(self):
        self.lose(self.ref)
        for number in range(1, 6):  # the reads are spent, and each wait below uses one of 5 tries
            retry.failed(self.flow, 'record', 'flow', 'd1', f'read-{number}')
        self.limits(record_retries=4)
        path = self.folder(self.old) / 'state.json'
        state = common.read_json(path)
        with self.subTest('its supervisor can still register'):
            common.write_json(path, {'status': 'starting'})
            self.waits('stop')
            self.assertEqual(self.stops, [])
            common.write_json(path, state)
        with self.subTest('an AP resume runs'), control.no_resume(self.old) as free:
            self.assertTrue(free)
            self.waits('stop')
        real, meta = control.no_resume, self.meta(self.old)
        late = '20991231-235959-decide-beef'

        @contextlib.contextmanager
        def resumed(sid):
            with real(sid) as free:
                self.make_session(self.flow, late, restore_from=self.old, status='running', **{
                    key: meta[key] for key in ('kind', 'target', 'decision')})
                yield free
        with self.subTest('a resume started a session during the stop'), \
                mock.patch.object(control, 'no_resume', resumed):
            self.waits('stop')
        with self.subTest('the queue keeps an old question'), mock.patch.object(
                questions, 'cancel', side_effect=questions.QuestionError('busy')):
            self.waits('stop')
        self.assertEqual((self.advance()['id'], len(self.launch.calls)), ('d2', 2))
        self.assertEqual(self.stops, [self.old, late])

    def test_a_record_that_only_gives_an_access_error_is_replaced_after_its_tries(self):
        self.limits(record_retries=0)
        with self.unreadable(self.ref, 'denied'):
            view = self.advance()
        self.assertEqual((view['id'], view['state'], view['recovery']), ('d2', 'running', self.ref))
        self.assertEqual((self.advance()['id'], self.stops), ('d2', [self.old]))

    def test_a_busy_answer_lock_starts_no_model(self):
        self.lose(self.ref)
        with mock.patch.object(decidelost.conductanswer, 'LOCK_WAIT_S', 0), \
                watch.answer_lock(self.sdir):
            self.waits('answer')
        self.assertEqual(self.advance()['id'], 'd2')

    def test_a_record_that_is_back_after_the_stop_keeps_its_questions(self):
        q = questions.add(self.flow, f'decision-{self.ref}', 'Which side?', 'both', 'recovery')
        raw = self.path(self.ref).read_bytes()
        self.lose(self.ref)
        real = decidelost.end_models

        def end_models(rec):
            self.path(self.ref).write_bytes(raw)
            return real(rec)
        with mock.patch.object(decidelost, 'end_models', end_models), \
                mock.patch.object(decidelost.decideask, 'drop_lost') as drop:
            self.advance()
        drop.assert_not_called()
        self.assertEqual((self.pointer(self.ref)['state'], self.decision_refs()), ('old', ['d1']))
        self.assertIn(q['qid'], [found['qid'] for found in flows.flow_questions(self.flow)])

    def test_an_event_with_no_text_is_no_source(self):
        self.lose(self.ref)
        with mock.patch.object(decide, 'flow_quiet', return_value=True):
            self.waits('quiet')  # the pointer has the event now
        self.path(self.ref).with_name('job.md').unlink()
        self.assert_ended('unrecovered', f'AP question list --flow {self.flow}')

    def test_with_no_start_left_the_recovery_ends(self):
        self.lose(self.ref)
        self.limits(record_retries=0, story_decision_starts=1)
        self.assert_ended('unrecovered', f'AP question list --flow {self.flow}')

    def test_the_old_record_that_comes_back_before_the_start_is_used(self):
        raw = self.path(self.ref).read_bytes()
        self.lose(self.ref)

        def starts_left(*_):
            self.path(self.ref).write_bytes(raw)
            return True
        with mock.patch.object(decidebudget, 'starts_left', starts_left):
            view = self.advance()
        # the driver stopped its model, not the user: it gets its retry
        self.assertEqual((view['id'], view['state'], [s['problem'] for s in view['starts']]),
                         ('d1', 'running', [decidelost.STOPPED, None]))
        self.assertEqual((self.pointer(self.ref)['state'], self.decision_refs()), ('old', ['d1']))
        control.check_resume(self.folder(view['session']), self.meta(view['session']))

    def test_the_questions_of_the_lost_decision_are_cancelled(self):
        driver = self.model_gives_up(self.ref)
        model = questions.add(self.flow, f'decision-{self.ref}', 'Which side?', 'both', 'recovery')
        other = questions.add(self.flow, decide.DRIVER, f'About decision {self.ref}2 (event x)?',
                              'another decision', 'recovery')
        self.lose(self.ref)
        self.assertEqual(self.handle()['state'], 'running')
        states = {q['qid']: q['state'] for q in flows.flow_questions(self.flow)}
        self.assertEqual([states[qid] for qid in (driver, model['qid'], other['qid'])],
                         ['cancelled', 'cancelled', 'open'])

    def test_an_old_model_that_does_not_stop_ends_the_recovery_with_no_new_model(self):
        self.lose(self.ref)
        self.limits(record_retries=2)
        self.stop_fails = True
        retry.failed(self.flow, 'record', 'flow', 'd1', 'read-1')
        for number in (2, 3):
            retry.failed(self.flow, 'record', 'flow', 'd1', f'read-{number}')
        for state in ('unreadable', 'unreadable', 'unrecovered', 'unrecovered'):
            view = self.advance()
            self.assertEqual((view['state'], view['session']), (state, self.old))
        self.assertEqual(self.lost_problems(self.ref), [('open', f'AP stop {self.old}')])
        self.assertEqual((self.decision_refs(), len(self.launch.calls)), (['d1'], 1))

    def test_a_pass_during_the_delay_of_the_stop_tries_no_stop(self):
        self.lose(self.ref)
        self.limits(record_retries=1, record_retry_delay='5m')
        for number in (1, 2):
            retry.failed(self.flow, 'record', 'flow', 'd1', f'read-{number}')
        self.stop_fails = True
        self.assertEqual(self.advance()['problem'], 'stop')
        self.stop_fails = False
        self.assertEqual((self.advance()['problem'], self.stops), ('stop', []))
        with mock.patch.object(common, 'now', return_value=time.time() + 301):
            self.assertEqual(self.advance()['state'], 'running')
        self.assertEqual(self.stops, [self.old])

    def test_a_caller_that_needs_no_result_is_remembered(self):
        raw = self.path(self.ref).read_bytes()
        self.path(self.ref).unlink()
        self.assertEqual(self.advance(abandon=True)['state'], 'unreadable')
        self.path(self.ref).write_bytes(raw)
        self.advance()
        self.assertTrue(self.decision(self.ref)['abandoned'])  # the record is back
        self.lose(self.ref)
        self.assert_ended('closed', None)

    def test_a_quiet_flow_keeps_the_recovery_open(self):
        self.lose(self.ref)
        with mock.patch.object(decide, 'flow_quiet', return_value=True):
            view = self.advance()
        self.assertEqual((view['state'], view['problem'], self.pointer(self.ref)['state']),
                         ('unreadable', 'quiet', 'pending'))
        self.assertEqual(self.advance()['id'], 'd2')

    def test_a_damaged_pointer_finds_the_new_decision(self):
        self.lose(self.ref)
        self.advance()
        self.path(self.ref).with_name('replaced.json').write_text('{', encoding='utf-8')
        self.assertEqual((self.advance()['id'], len(self.launch.calls)), ('d2', 2))


class RecoverReview(Lost, prompt_tests.NoStartCase):
    """The recovery of the findings question of a plan review reads the findings again."""

    def test_the_new_job_holds_each_finding_also_with_no_old_job(self):
        for others in ((), ('job.md',)):
            with self.subTest(gone=others):
                self.limits()
                w = self.ask(dict(self.APPLY, options=[prompt_tests.REVIEW_ALL, f'None {others}']))
                ref = self.handle(w)['ref']
                self.lose(ref, *others)
                self.assertEqual(self.handle(w)['state'], 'running')
                new = self.decision(decide.current(ref))
                self.assertEqual(new['recovery'], ref)
                self.assertIn('\n1 MAJOR: Task 1 - no test of the lock\n2 MINOR: Task 2 - a wrong '
                              'file name\n', Path(new['job']).read_text('utf-8'))

    def test_findings_that_are_gone_end_the_recovery(self):
        w = self.ask(self.APPLY)
        ref = self.handle(w)['ref']
        self.lose(ref)
        state = common.read_json(self.sdir / 'state.json')
        del state['review_findings'], state['waiting']['review']['findings']
        common.write_json(self.sdir / 'state.json', state)
        for _ in range(2):
            self.assertEqual(decide.advance(ref)['state'], 'unrecovered')
        self.assertEqual((len(self.launch.calls), self.decision_refs()), (1, ['d1', 'd2']))
        self.assertEqual(len(self.lost_problems(ref)), 1)


class RecoverPlanChange(Lost, decisions.DecisionCase):
    """The plan of a change request shows whether the lost decision did its work."""

    PLAN = '# Plan: x\n\n## Overview\nx\n\n### Task 1: one\n\n- [ ] a\n- [ ] run the tests\n'

    def setUp(self):
        super().setUp()
        self.plan = self.repo / 'docs' / 'plans' / 'x.md'
        self.plan.parent.mkdir(parents=True, exist_ok=True)
        self.plan.write_text(self.PLAN, encoding='utf-8')
        self.subject = {'story': '1', 'file': 'docs/plans/x.md'}
        self.rec = self.begin('plan-change', self.subject)

    def change_plan(self):
        self.plan.write_text(self.PLAN.replace('- [ ] a', '- [ ] a\n- [ ] b'), encoding='utf-8')

    def test_a_plan_with_the_change_needs_no_decision(self):
        for result in ({'outcome': 'fixed', 'summary': 'added b'}, None):  # None: it is lost too
            with self.subTest(result=result):
                self.limits()
                self.plan.write_text(self.PLAN, encoding='utf-8')
                rec, models = self.begin('plan-change', self.subject), len(self.launch.calls)
                self.change_plan()
                self.end(rec, result=result)
                self.lose(rec['ref'])
                self.assertEqual(self.advance(rec)['state'], 'closed')
                self.assertEqual(len(self.launch.calls), models)

    def test_half_an_edit_of_a_model_that_did_not_finish_is_no_change(self):
        for status, result in (('running', None), ('failed', None),
                               ('done', {'outcome': 'gave-up', 'summary': 'no answer'})):
            with self.subTest(status=status):
                self.limits()
                self.plan.write_text(self.PLAN, encoding='utf-8')
                rec, models = self.begin('plan-change', self.subject), len(self.launch.calls)
                self.change_plan()
                self.end(rec, status=status, result=result)
                self.lose(rec['ref'])
                view = self.advance(rec)
                self.assertEqual((view['state'], view['recovery']), ('running', rec['ref']))
                self.assertEqual(len(self.launch.calls), models + 1)

    def test_a_second_change_request_does_not_adopt_the_replacement_of_the_first(self):
        self.lose(self.rec['ref'])
        self.assertEqual(self.advance(self.rec)['id'], 'd2')
        self.assertIsNone(conductprompt.newest_decision(self.flow, 'plan-change', self.subject,
                                                        after='d1'))

    def newest(self, after=None):
        return conductprompt.newest_decision(self.flow, 'plan-change', self.subject, after=after)

    def test_a_search_finds_a_decision_whose_record_cannot_be_read(self):
        ref = self.rec['ref']
        for how in ('missing', 'damaged', 'denied'):
            with self.subTest(how=how), self.unreadable(ref, how):
                self.assertEqual(self.newest(), ref)
                self.assertIsNone(self.newest(after=self.rec['id']))
                self.assertIsNone(conductprompt.newest_decision(
                    self.flow, 'plan-change', dict(self.subject, story='2')))

    def test_a_search_skips_a_replacement_whose_record_cannot_be_read(self):
        self.lose(self.rec['ref'])
        new = self.advance(self.rec)
        with self.unreadable(new['ref']):
            self.assertEqual(self.newest(), self.rec['ref'])  # its pointer has the event
            self.assertIsNone(self.newest(after=self.rec['id']))

    def test_a_plan_that_is_gone_is_no_source(self):
        self.plan.unlink()
        self.lose(self.rec['ref'])
        self.assertEqual(self.advance(self.rec)['state'], 'unrecovered')

    def test_the_real_state_of_the_other_events(self):
        for event, name in (('run-failed', 'newer_run'), ('design-format', 'design_ready')):
            rec = {'event': event, 'flow': self.flow, 'folder': str(self.repo),
                   'subject': {'story': '1', 'session': 's', 'file': 'docs/plans/x.md'}}
            for found, real in (((True, None), 'done'), ((False, 'session'), 'gone'),
                                ((False, 'no-run'), 'open')):
                with self.subTest(event=event, real=real), \
                        mock.patch.object(decidecheck, name, return_value=found):
                    self.assertEqual(decidecheck.over(rec), real)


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
        self.checks = ('passed',)  # the user fixed the cause: the retry check is good
        view, attempt = decide.advance(ref), mock.Mock()
        with self.unreadable(ref, 'damaged') as path:
            raw = path.read_bytes()
            self.assertFalse(conductfix.keep_sha(view))
            self.assertEqual(conductfix.gave_up(
                self.conductor, '1', CI, conductfix.entry_of(self.story('1'), CI), view, attempt),
                WAIT)
            self.assertEqual(path.read_bytes(), raw)
        attempt.assert_not_called()
        self.assertEqual(self.handle(), FIXED)
        self.assertEqual(conductfix.checked(self.flow, '1', self.story('1')),
                         ('sha-1', fix_tests.PR))

    def test_a_fix_that_is_published_or_merged_needs_no_decision(self):
        for event, fields in ((CI, {'published_sha': 'sha-2'}), (MERGE, {'published_sha': 'sha-3'}),
                              (CI, {'state': 'done', 'merged_sha': 'm-1'})):
            with self.subTest(event=event, fields=fields):
                subject = {'story': '1', 'pr': fix_tests.PR} if event == CI else {'story': '1'}
                ref, models = decide.start(self.flow, event, 'x', subject)['ref'], \
                    len(self.launch.calls)
                flows.record_step(self.flow, '1', **fields)
                self.lose(ref)
                self.assertEqual(decide.advance(ref)['state'], 'closed')
                self.assertEqual(len(self.launch.calls), models)

    def test_a_refuted_fix_of_the_new_decision_starts_no_further_attempt(self):
        ref = self.first()
        self.lose(ref)
        self.assertEqual(self.handle(), WAIT)
        new = decide.current(ref)
        self.assertEqual(new, f'{self.flow}.d2')
        self.model_ends(new, {'outcome': 'fixed', 'summary': 'fixed the test'})
        for _ in range(2):
            self.assertEqual(self.handle(), WAIT)
        view = decide.advance(ref)
        self.assertEqual((view['state'], view['problem']), ('unrecovered', 'checks'))
        self.assertEqual((self.cycle()['refs'], len(self.launch.calls)), ([ref], 2))
        self.assertEqual(self.lost_problems(ref), [
            ('open', f'AP design step 1 --flow {self.flow} --state queued')])

    def test_the_accepted_retry_of_a_lost_decision_goes_on_in_the_new_one(self):
        grant = {'question': 'q90', 'by': 'user', 'starts': 3}
        self.limits(record_retries=0, story_decision_starts=1)
        decide.start(self.flow, MERGE, 'x', {'story': '1'})  # it uses the budget of the story
        ref = decide.start(self.flow, CI, 'x', {'story': '1', 'pr': fix_tests.PR}, grant=grant)['ref']
        self.lose(ref)
        self.limits(record_retries=0, story_decision_starts=1)
        self.assertTrue(decidebudget.grant_used(self.flow, 'q90'))
        self.assertEqual(decidebudget.story_starts(self.flow, '1'), 1)
        view = decide.advance(ref)
        self.assertEqual((view['state'], view['grant']), ('running', dict(grant, starts=2)))
        self.assertEqual(decidebudget.story_starts(self.flow, '1'), 1)

    def test_the_commit_of_the_new_decision_goes_on_with_no_result(self):
        ref = self.first()
        self.lose(ref)
        self.assertEqual(self.handle(), WAIT)
        with mock.patch.object(conductprogress, 'fix_commit', return_value='sha-9'), \
                mock.patch.object(conductprogress, 'open_stage', return_value=conductprogress.RAN):
            self.model_ends(decide.current(ref), {'outcome': 'gave-up', 'summary': 'no time'})
            self.assertEqual(self.handle(), conductfix.TAKEN)
        self.assertEqual(self.lost_problems(ref), [])
        self.assertNotEqual(flows.load_flow(self.flow)['steps']['1']['state'], 'blocked')

    def test_the_callers_read_the_record_of_the_new_decision(self):
        ref = self.first()
        self.lose(ref)
        self.handle()
        new = decide.current(ref)
        self.request = 'closed'  # only the user can change it: the path of today
        self.model_ends(new, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.assertEqual(self.handle(), conductfix.USER)
        view = dict(decide.advance(ref), sha='sha-9', checked_pr=fix_tests.PR)
        self.assertTrue(conductfix.keep_sha(dict(view, ref=ref)))
        self.assertEqual(self.decision(new)['sha'], 'sha-9')
        self.assertEqual(conductfix.checked(self.flow, '1', self.story('1')),
                         ('sha-9', fix_tests.PR))

    def test_a_cause_that_is_gone_waits_for_the_record(self):
        ref = self.first(MERGE)
        with self.unreadable(ref):
            self.assertEqual(self.handle(MERGE, gone=lambda: True), WAIT)
        self.assertEqual(self.cycle(MERGE)['refs'], [ref])

    def test_a_story_that_leaves_its_stages_waits_since_a_model_can_still_run(self):
        ref = self.first()
        model = self.decision(ref)['session']
        self.limits(record_retries=5)  # no recovery here: only the wait
        with self.unreadable(ref):
            self.assertFalse(conductfix.settled(self.flow, '1', self.story('1'), 'gone'))
            self.assertEqual(self.stops, [])
            self.assertFalse(conductfix.settled(self.flow, '1', self.story('1'), 'gone', stop=True))
            self.assertEqual(self.stops, [model])  # no later pass can follow a story that ended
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


class RecoverEpic(Lost, fix_tests.FixCase):
    """The remote says whether the lost decision of the epic did its work."""

    def setUp(self):
        super().setUp()
        self.git = autopilot_epicgit.build(self, pr=fix_tests.PR)

    def start(self, event):
        return decide.start(self.flow, event, 'the event text',
                            epicstory.subject(event, flows.load_flow(self.flow)))['ref']

    def test_a_pushed_fix_needs_no_decision(self):
        ref = self.start(CI)
        self.git.work({'README.md': 'fixed\n'}, push=False)
        self.lose(ref)
        with mock.patch.object(remotes, 'remote_sha', return_value=None):
            self.assertEqual(decidecheck.over(self.facts(ref)), 'lookup')
        self.assertEqual(decidecheck.over(self.facts(ref)), 'open')  # a local commit is no fix
        self.git.work({'README.md': 'fixed again\n'})
        self.assertEqual(decide.advance(ref)['state'], 'closed')
        self.assertEqual(len(self.launch.calls), 1)

    def facts(self, ref):
        job = decidestore.read_job(*decide.parse_ref(ref))
        return {'flow': self.flow, 'event': job['event'], 'subject': job['subject'],
                'at_start': job['state'], 'folder': None}

    def test_a_remote_that_never_answers_ends_the_recovery(self):
        ref = self.start(MERGE)
        self.lose(ref)
        self.limits(record_retries=1)
        for number in (1, 2):
            retry.failed(self.flow, 'record', epicstory.EPIC_ID, 'd1', f'read-{number}')
        with mock.patch.object(remotes, 'remote_sha', return_value=None):
            for state in ('unreadable', 'unrecovered', 'unrecovered'):
                self.assertEqual(decide.advance(ref)['state'], state)
        self.assertEqual((len(self.launch.calls), len(self.lost_problems(ref))), (1, 1))

    def test_a_pass_during_the_delay_of_the_lookup_does_not_ask_the_remote(self):
        ref = self.start(CI)
        self.lose(ref)
        self.limits(record_retries=1, record_retry_delay='5m')
        for number in (1, 2):
            retry.failed(self.flow, 'record', epicstory.EPIC_ID, 'd1', f'read-{number}')
        with mock.patch.object(remotes, 'remote_sha', return_value=None) as asked:
            for _ in range(3):
                view = decide.advance(ref)
                self.assertEqual((view['state'], view['problem']), ('unreadable', 'lookup'))
            self.assertEqual(asked.call_count, 1)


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
            self.restart_conductor()
            self.assertIsNone(self.advance())
            self.assertEqual(self.states()['3'], 'running')
            self.assertEqual((self.refs(run), self.story('1')['run_session']), ([ref], run))
            self.assertEqual(self.tries(ref), 2)
        self.assertIsNone(self.advance())
        self.assertEqual(decide.advance(ref)['state'], 'running')  # the same decision goes on
        self.assertEqual(len(self.run_failed()), 1)


class WholePath(Lost, fail_tests.FailCase):
    """Story 1 has the decision whose record is lost. Each pass is one of the conductor process, and
    story 3 takes its next step in the same passes."""

    REVIEW = {**prompt_tests.NoStartCase.APPLY, 'id': 1, 'review': {'step': 'apply'}}

    def setUp(self):
        super().setUp()
        conductrec.update(self.flow, step='stories')

    # the two decisions of story 1 -----------------------------------------------------------------

    def failed_run(self):
        """The run of story 1 failed, and the decision for it runs: (the run, the ref)."""
        run = self.fail_run('1')
        self.pass_on()
        [ref] = self.refs(run)
        return run, ref

    def review(self):
        """The plan review of story 1 asks which findings to apply, and the decision for it runs: (the
        plan session, the ref)."""
        self.pass_on(2)  # the worktrees, then the plan sessions
        plan = self.story('1')['plan_session']
        path = self.folder(plan) / 'state.json'
        common.write_json(path, dict(common.read_json(path), status='waiting', waiting=self.REVIEW,
                                     review_findings=prompt_tests.NoStartCase.FINDINGS))
        self.pass_on()
        [ref] = [v for v in self.record()['handled'].values() if decide.REF_RE.fullmatch(v)]
        self.assertEqual(self.decision(ref)['event'], 'review-choice')
        return plan, ref

    # the passes -----------------------------------------------------------------------------------

    def pass_on(self, count=1):
        for _ in range(count):
            self.assertIsNone(self.step())

    def beside(self):
        """One pass in which story 3 takes its next step: its plan is ready, its run starts, or its
        run is done. Three of them are possible."""
        before = self.story('3')
        if before['stage'] == 'plan':
            self.end_plan('3')
        elif before['run_session']:
            self.end(before['run_session'])
        self.pass_on()
        after = self.story('3')
        self.assertNotEqual((after['stage'], after['run_session']),
                            (before['stage'], before['run_session']))

    def at(self, seconds):
        return mock.patch.object(common, 'now', return_value=time.time() + seconds)

    # the two ends of story 1 ----------------------------------------------------------------------

    def is_fixed(self, run, ref):
        """The model of the decision ref resumes the run: story 1 follows the new run to its end."""
        new = self.resume(run, 'run')
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'resumed the run'})
        self.pass_on()
        self.assertEqual(self.story('1')['run_session'], new)
        self.end(new)
        self.pass_on()
        self.assertEqual((self.story('1')['stage'], self.decision(ref)['outcome']),
                         ('ran', 'fixed'))

    def is_blocked(self):
        """Story 1 and its dependent are blocked with the owner action, and the flow goes on. A restart
        changes nothing: no model starts, and no question comes."""
        models, asks = len(self.launch.calls), len(flows.flow_questions(self.flow))
        self.restart_conductor()
        self.pass_on(2)
        info = flows.load_flow(self.flow)
        self.assertEqual((self.states()['1'], self.states()['2']), ('blocked', 'blocked'))
        self.assertIn(flows.requeue_command(self.flow, '1'), info['steps']['1']['reason'])
        self.assertNotIn(info['state'], flows.QUIET_STATES)
        self.assertEqual((len(self.launch.calls), len(flows.flow_questions(self.flow))),
                         (models, asks))

    def owner_action(self, ref):
        self.assertEqual(self.lost_problems(ref),
                         [('open', flows.requeue_command(self.flow, '1'))])

    # the cases ------------------------------------------------------------------------------------

    def test_a_short_read_failure(self):
        run, ref = self.failed_run()
        self.limits(record_retries=5)
        for number, how in enumerate(('missing', 'damaged', 'denied'), start=1):
            with self.subTest(how=how), self.unreadable(ref, how):
                self.beside()
                self.assertEqual(self.tries(ref), number)
        self.is_fixed(run, ref)
        self.assertEqual((len(self.launch.calls), self.stops, self.lost_problems(ref)), (1, [], []))

    def test_a_missing_and_a_damaged_record_that_the_mirror_gives_back(self):
        self.mirror_on()
        run, ref = self.failed_run()
        self.limits(record_retries=1)
        self.lose_record(ref, 'missing')
        self.beside()
        self.assertEqual(self.restores(), [])  # a try is left
        self.beside()
        self.limits(record_retries=0)  # the read that worked removed the tries of the first loss
        self.lose_record(ref, 'damaged')
        self.beside()
        self.assertEqual([reason for _, reason in self.restores()], [
            f'decisions/d1/decision.json was {how} in the state folder'
            for how in ('missing', 'damaged')])
        self.assertTrue((common.flow_dir(self.flow) / 'flow.json').is_file())
        self.is_fixed(run, ref)
        self.assertEqual((len(self.launch.calls), self.stops, self.lost_problems(ref)), (1, [], []))

    def test_a_record_that_never_comes_back_gets_one_new_decision(self):
        run, ref = self.failed_run()
        old = self.decision(ref)['session']
        self.limits(record_retries=2)
        self.lose_record(ref, 'damaged')
        for models in (1, 1, 2):
            self.beside()
            self.assertEqual(len(self.launch.calls), models)
        self.assertEqual((self.tries(ref), self.stops, self.refs(run)), (3, [old], [ref]))
        self.is_fixed(run, decide.current(ref))
        self.assertEqual((len(self.launch.calls), self.lost_problems(ref)), (2, []))

    def test_a_new_decision_with_no_result_blocks_the_story(self):
        run, ref = self.failed_run()
        self.lose(ref)
        self.beside()
        new = decide.current(ref)
        for _ in range(fail_tests.STARTS):
            self.assertEqual(self.states()['1'], 'running')
            self.model_ends(new, {'outcome': 'gave-up', 'summary': 'no fix found'})
            self.pass_on()
        self.is_blocked()
        self.owner_action(ref)
        self.assertEqual(len(self.launch.calls), 1 + fail_tests.STARTS)
        self.beside()

    def test_a_source_review_with_no_session_record_blocks_the_story(self):
        plan, ref = self.review()
        self.lose(ref)
        (self.folder(plan) / 'session.json').unlink()
        self.beside()
        self.is_blocked()
        self.owner_action(ref)
        self.assertEqual((len(self.launch.calls), flows.flow_questions(self.flow)), (1, []))
        self.assertIn(plan, self.stops)
        self.beside()

    def test_a_source_review_with_no_findings_blocks_the_story(self):
        plan, ref = self.review()
        self.lose(ref)
        path = self.folder(plan) / 'state.json'
        common.write_json(path, dict(common.read_json(path), review_findings=[]))
        self.beside()
        self.is_blocked()
        self.owner_action(ref)
        self.assertEqual((len(self.launch.calls), flows.flow_questions(self.flow)), (1, []))
        self.beside()

    def test_a_source_review_whose_folder_is_gone_blocks_the_story_after_its_question(self):
        """The decision is `closed`, and its plan session never ends: the story must not wait for it."""
        plan, ref = self.review()
        self.lose(ref)
        self.assertIn(Path(self.tmp.name), self.folder(plan).parents)  # the folder of this test
        shutil.rmtree(self.folder(plan))
        self.beside()
        self.pass_on()
        self.assertEqual((decide.advance(ref)['state'], self.lost_problems(ref)),
                         ('closed', [('solved', None)]))
        [q] = self.story_asks()
        self.assertEqual((q['options'], q['recommend']['choice']),
                         ([conductor.STOP_FLOW, 'Plan again'], 1))
        prompt_tests.timer_answer(self.flow, q['qid'])
        self.beside()
        self.is_blocked()
        self.assertEqual(len(self.launch.calls), 1)

    def test_failures_that_repeat_after_each_restart_of_the_conductor(self):
        run, ref = self.failed_run()
        self.limits(record_retries=2, record_retry_delay='5m')
        self.lose_record(ref, 'missing')
        for number in (1, 2, 3):
            with self.at(301 * (number - 1)):
                # the second pass is in the delay, or after the recovery: it counts nothing more
                for one in (self.pass_on, self.beside) if number == 1 else (self.beside, self.pass_on):
                    self.restart_conductor()
                    one()
                    self.assertEqual((self.tries(ref), len(self.launch.calls)),
                                     (number, 2 if number == 3 else 1))
        # each new record is lost too, until the story has no decision start left
        self.limits(record_retries=0, story_decision_starts=3)
        for models in (3, 3):
            newest = decide.current(ref)
            self.lose_record(newest, 'missing')
            self.restart_conductor()
            self.pass_on()
            self.assertEqual(len(self.launch.calls), models)
        self.assertEqual(newest, f'{self.flow}.d3')
        self.is_blocked()
        self.owner_action(newest)


class WholeDesign(Lost, conductor_tests.ConductCase):
    """The design stage has no other story: a source that is gone gets the driver question of today."""

    def test_a_design_session_whose_folder_is_gone_asks_and_the_flow_does_not_stop(self):
        self.ask()
        self.assertIsNone(self.step())
        ref = f'{self.flow}.d1'
        self.lose(ref)
        self.assertIn(Path(self.tmp.name), self.sdir.parents)  # the folder of this test
        self.sup.log.close()  # Windows removes no open file
        shutil.rmtree(self.sdir)
        for _ in range(3):
            self.assertIsNone(self.step())
        [q] = self.driver_asks()
        self.assertEqual((q['options'], q['recommend']['summary']),
                         ([conductor.STOP_FLOW, conductor.DESIGN_AGAIN], conductor.DESIGN_AGAIN))
        self.assertEqual((decide.advance(ref)['state'], len(self.launch.calls)), ('closed', 1))
        self.assertNotIn(flows.load_flow(self.flow)['state'], flows.QUIET_STATES)


if __name__ == '__main__':
    unittest.main()

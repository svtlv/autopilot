"""The upgrade from the 2.2.1 plugin: a pending decision whose old plugin is gone.

Each test restores the 2.2.1 fixture (`legacy_state`) into its own new folder. Its flow `deciding`
has one open decision: the supervisor of its model is dead, and its `job.md` names the skill text
and the driver of the old plugin, which do not exist. The driver commands are real processes, and so
is the supervisor of each new start (`AUTOPILOT_LAUNCH_METHOD=popen`, through `launch_reserved`).
The decision model is a fake `claude`:

    ask     it runs the `question add` command of its job and writes the outcome `asked`
    fail    it ends with exit code 3 and no result

The rules that need no process (a live model, a stop of the user, a kill in the repair, the budget)
are in test_autopilot_decision. This file starts real supervisors and waits for them, so it is in
INTEGRATION of scripts/run_tests.py.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, control, decide, decidejob, decidelegacy, flows, questions, resources, sessions,
    watchdog)
import legacy_state  # noqa: E402
from autopilot_driver.supervisor import Supervisor  # noqa: E402
import test_autopilot_kill as kill  # noqa: E402  (a module import: its tests do not run twice)
import test_autopilot_upgrade as upgrade  # noqa: E402  (no test of it runs twice)
from test_autopilot_conductor_end_git import lines  # noqa: E402

MODEL = '''\
import json, os, re, shlex, subprocess, sys
from pathlib import Path
if '--version' in sys.argv:
    print('cli 0.169.0')
    sys.exit(0)
if 'auth' in sys.argv:
    print(json.dumps({'loggedIn': True}))
    sys.exit(0)
path = re.search('job file (.+) and do exactly', ' '.join(sys.argv))[1]
job = Path(path).read_text(encoding='utf-8')
with open(os.environ['FAKE_MODEL_CALLS'], 'a', encoding='utf-8') as calls:
    calls.write(json.dumps({'job': job}) + '\\n')
if os.environ['FAKE_DECIDE_MODE'] == 'fail':
    sys.exit(3)
command = re.search('^- `(.+ question add --flow .+)`$', job, re.M)[1]
args = shlex.split(command.replace('<N>', '1').replace('<one line>', 'confirm the backend'))
out = subprocess.run(args, check=True, capture_output=True, encoding='utf-8')
result = re.search('Write exactly one JSON object to `(.+)`:$', job, re.M)[1]
Path(result).write_text(json.dumps({'outcome': 'asked', 'summary': 'asked the user',
                                    'qid': json.loads(out.stdout)['qid']}), encoding='utf-8')
'''
SECRET = 'sk-live-0123456789abcdef'


class LegacyDecision(upgrade.UpgradeCase):
    """The flow `deciding` of the fixture and the fake decision model."""

    model = MODEL

    def setUp(self):
        super().setUp()
        self.flow, self.ref = self.old.deciding, self.old.decision
        self.env['FAKE_DECIDE_MODE'] = 'ask'
        self.addCleanup(self.end_models)
        rec = self.decision()
        self.job, self.lost = Path(rec['job']), rec['starts'][-1]['session']
        self.old_job = self.job.read_text(encoding='utf-8')

    def end_models(self):
        """No supervisor outlives the test: it would write into the folder that the test removes."""
        kill.stop_sessions(self.state)
        self.wait_for(lambda: all(common.owner_gone(*owner) for owner in self.owners() if owner[0]),
                      'end of each process', ending=True)

    def decision(self):
        return decide.read_record(*decide.parse_ref(self.ref))

    def edit(self, **fields):
        """Change the record of the decision as 2.2.1 could have left it."""
        decide.save({**self.decision(), **fields})
        self.before = upgrade.files_of(self.state)

    def recover(self):
        """What `flow recover` gives for the flow."""
        return self.ap('flow', 'recover', '--flow', self.flow, '--json')

    def wait(self):
        """`decide wait` calls `decide.advance`, as the conductor does, until the end."""
        return self.ap('decide', 'wait', self.ref, '--timeout', '60')

    def status(self, sid):
        return common.read_json(self.state / 'sessions' / sid / 'state.json')

    def model_ends(self):
        """Wait for the end of the model of the newest start and of its supervisor."""
        sid = self.decision()['starts'][-1]['session']
        self.wait_for(lambda: self.status(sid).get('status') in sessions.ENDED, 'end of the model')
        self.wait_for(lambda: common.owner_gone(self.status(sid)['pid'],
                                                self.status(sid).get('pid_token')),
                      'end of the supervisor')
        return sid

    def jobs(self):
        """The job texts that the fake model read, in order."""
        return [call['job'] for call in lines(self.model_calls)]

    def watch(self, sid):
        """What a check of the watchdog does with a session."""
        everyone = watchdog.load_sessions()
        return watchdog.decide(everyone[sid], everyone, common.now())

    def driver_questions(self):
        return [q for q in flows.flow_questions(self.flow) if q['from'] == decide.DRIVER]

    def assert_gave_up(self, problem):
        """The decision gave up, and the user has one open question. The flow is a SIMPLE flow, so no
        other story can go on: the question recommends a new try, never the stop answer."""
        rec = self.decision()
        self.assertEqual((rec['state'], rec['outcome'], rec['problem']),
                         ('settled', 'gave-up', problem))
        [question] = self.driver_questions()
        self.assertEqual((question['qid'], question['state'], question['recommend']['summary']),
                         (rec['driver_question'], 'open', decide.OPTIONS[1]))
        return question

    def assert_nothing_changed(self):
        self.assertEqual(upgrade.files_of(self.state), self.before)
        self.assertEqual(self.jobs(), [])


class Repaired(LegacyDecision):

    def test_flow_recover_writes_a_new_job_and_starts_the_model_again(self):
        old_files = decidelegacy.old_paths(self.old_job)
        self.assertEqual([Path(p).is_relative_to(self.old.old_plugin) for p in old_files],
                         [True, True])
        self.assertFalse(any(Path(p).exists() for p in old_files))
        self.assertTrue(decidelegacy.stale(self.decision()))
        # the watchdog leaves the lost session: it would start a model with the old job
        self.assertEqual(self.watch(self.lost),
                         (watchdog.SKIP, 'legacy job: AP flow recover', False))

        items = self.recover()['items']
        self.assertEqual([i['action'] for i in items], ['continue'])  # no `resume` of the model
        rec, job = self.decision(), self.job.read_text(encoding='utf-8')
        self.assertIn(f'"{sys.executable}" "{common.SCRIPT}" question add', job)
        self.assertIn(resources.read_text('decision-model.md').rstrip(), job)
        self.assertNotIn(str(self.old.old_plugin), job)
        self.assertIn('Question: Which cache backend?', job)  # the event text of 2.2.1
        self.assertFalse(decidelegacy.stale(rec))
        sha = legacy_state.sha256(self.job.read_bytes())
        self.assertEqual([(s['problem'], bool(s['end'])) for s in rec['starts']],
                         [(decidelegacy.PROBLEM, True), (None, False)])
        self.assertEqual((rec['job_sha'], rec['starts'][-1]['job_sha']), (sha, sha))
        self.assertNotEqual(rec['starts'][-1]['session'], self.lost)
        old = self.status(self.lost)
        self.assertEqual((old['status'], old['last_error']), ('stopped', decidelegacy.ENDED))
        self.assertEqual(self.watch(self.lost).action, watchdog.SKIP)
        self.assertEqual(len(self.log(reason=decidelegacy.PROBLEM)), 1)

        self.model_ends()
        self.assertEqual(self.jobs(), [job])
        # a second `flow recover` finds nothing to repair
        before = upgrade.files_of(self.state)
        self.assertEqual(self.recover()['items'], items)
        self.assertEqual(upgrade.files_of(self.state), before)

        settled = self.wait()
        self.assertEqual((settled['state'], settled['outcome']), ('settled', 'asked'))
        self.assertEqual(self.driver_questions(), [])
        self.assertEqual(set(rec), set(json.loads(self.before[
            self.job.with_name('decision.json').relative_to(self.state).as_posix()])))
        self.assertEqual(sorted(p.name for p in self.job.parent.iterdir()),
                         ['decision.json', 'event.txt', 'job.md', 'out', 'starts.json'])
        self.assert_same_formats()

    def test_the_model_that_the_lost_supervisor_left_ends_first(self):
        script = self.state.parent / 'old-model.py'
        script.write_text('import time\ntime.sleep(120)\n', encoding='utf-8')
        argv = [str(script), '-p', decidejob.prompt_for(self.job)]
        model = subprocess.Popen([sys.executable, *argv], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        reaper = threading.Thread(target=model.wait, daemon=True)  # a zombie looks alive
        reaper.start()
        self.addCleanup(reaper.join, 10)
        self.addCleanup(model.kill)
        folder = self.state / 'sessions' / self.lost
        for name, fields in (('session.json', {'argv': argv}),
                             ('state.json', {'child_pid': model.pid, 'child_token': None,
                                             'spawning': False})):
            common.write_json(folder / name, {**common.read_json(folder / name), **fields})
        self.recover()
        reaper.join(10)
        self.assertIsNotNone(model.returncode)
        self.assertEqual([s['problem'] for s in self.decision()['starts']],
                         [decidelegacy.PROBLEM, None])
        self.model_ends()  # Windows does not remove the folder of a running model

    def test_a_resume_that_a_kill_cut_is_closed_with_the_old_session(self):
        # the old session has its `resumed as` mark, and the new one has no supervisor yet: the
        # watchdog would finish that resume, also after the repair settled the decision
        new = '20261216-120200-decide-0001'
        old, folder = self.state / 'sessions' / self.lost, self.state / 'sessions' / new
        meta = common.read_json(old / 'session.json')
        common.write_json(old / 'session.json', dict(meta, created=common.now() - 7200))
        common.write_json(folder / 'session.json', dict(
            meta, restore_from=self.lost, created=common.now() - 3600))
        common.write_json(folder / 'state.json', {'status': 'starting'})
        common.write_json(old / 'state.json', dict(
            self.status(self.lost), status='stopped', last_error=f'resumed as {new}'))
        journal = old / 'ops' / 'resume.json'
        common.write_json(journal, {'kind': 'resume', 'data': {'session': new}})
        self.recover()
        self.assertFalse(journal.exists())
        self.assertEqual(self.watch(self.lost).action, watchdog.SKIP)
        self.assertEqual(self.watch(new).action, watchdog.SKIP)  # no supervisor registered it
        self.model_ends()  # Windows does not remove the folder of a running model

    def test_the_step_of_the_conductor_repairs_it_with_no_flow_recover(self):
        settled = self.wait()
        self.assertEqual((settled['state'], settled['outcome']), ('settled', 'asked'))
        self.assertEqual([s['problem'] for s in settled['starts']], [decidelegacy.PROBLEM, None])
        self.assertEqual(self.status(self.lost)['last_error'], decidelegacy.ENDED)
        self.assertEqual(len(self.jobs()), 1)
        self.assertNotIn(str(self.old.old_plugin), self.jobs()[0])


class GivesUp(LegacyDecision):

    def test_a_decision_that_had_its_retry_gets_one_more_start(self):
        self.env['FAKE_DECIDE_MODE'] = 'fail'
        begun = self.decision()['starts'][-1]
        first = dict(begun, session='20261216-120100-decide-0000', end=begun['time'],
                     problem='session-failed')
        del first['newest']
        self.edit(starts=[first, begun])
        self.recover()
        rec = self.decision()
        self.assertEqual((rec['state'], [s['problem'] for s in rec['starts']]),
                         ('running', ['session-failed', decidelegacy.PROBLEM, None]))
        settled = self.wait()  # that start fails too: there is no retry left
        self.assertEqual([s['problem'] for s in settled['starts']],
                         ['session-failed', decidelegacy.PROBLEM, 'session-failed'])
        self.assert_gave_up('session-failed')
        self.assertEqual(len(self.jobs()), 1)

    def test_with_no_claude_the_timer_takes_a_new_try_and_never_stops_the_flow(self):
        self.env['PATH'] = autopilot_fence.path_without('claude', self.env['PATH'])
        self.recover()
        question = self.assert_gave_up('no-cli')
        self.assertEqual(self.jobs(), [])
        shown = questions.shown(question['qid'])
        self.assertEqual((shown['recommended'], shown['auto_answer_in_s'] > 0),
                         (decide.OPTIONS[1], True))
        with mock.patch.object(questions, 'now', return_value=common.now() + 30 * 86400):
            [found] = questions.list_questions(self.flow)['questions']  # a month later
        self.assertEqual((found['state'], found['answer']['by'], found['answer']['summary']),
                         ('answered', 'auto', decide.OPTIONS[1]))
        self.assertNotIn(flows.load_flow(self.flow)['state'], flows.STOP_STATES)

    def test_a_job_with_a_secret_is_not_written(self):
        event = self.job.with_name('event.txt')
        event.write_text(f'the runner printed: claude --api-key {SECRET}\n', encoding='utf-8')
        self.recover()
        self.assert_gave_up('secret')
        self.assertEqual(self.job.read_text(encoding='utf-8'), self.old_job)
        event.unlink()  # 2.2.1 wrote it: no other file holds the secret
        for name, raw in upgrade.files_of(self.state).items():
            self.assertNotIn(SECRET.encode(), raw, name)
        self.assertEqual(self.jobs(), [])
        # the lost session of a settled decision needs nothing
        self.assertEqual(self.status(self.lost)['status'], 'stopped')


class NotTouched(LegacyDecision):

    def test_a_job_whose_plugin_is_there(self):
        for path in decidelegacy.old_paths(self.old_job):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text('2.2.1\n', encoding='utf-8')
        items = self.recover()['items']
        self.assertIn(f'AP resume {self.lost}', [i['command'] for i in items])  # as before
        self.assert_nothing_changed()
        self.assertEqual(self.watch(self.lost).action, watchdog.RESTART)

    def test_a_flow_that_ended(self):
        path = common.flow_dir(self.flow) / 'flow.json'
        info = common.read_json(path)
        for state in flows.QUIET_STATES:
            with self.subTest(state=state):
                common.write_json(path, dict(info, state=state))
                self.before = upgrade.files_of(self.state)
                self.recover()
                self.assert_nothing_changed()

    def test_a_stop_that_a_kill_left_in_the_inbox(self):
        common.write_json(self.state / 'sessions' / self.lost / 'inbox' / '1.json', {'stop': True})
        self.before = upgrade.files_of(self.state)
        items = self.recover()['items']
        after, folder = upgrade.files_of(self.state), f'flows/{self.flow}/'
        [q] = self.driver_questions()  # the command asks the user, and it changes nothing else
        self.assertEqual({name for name in after if after[name] != self.before.get(name)},
                         {folder + 'blocked-1.md', f"{folder}questions/q{q['seq']}.json",
                          folder + 'leases/driver.json'})
        self.assertEqual((set(self.before) - set(after), self.jobs()), (set(), []))
        self.assertNotEqual(self.status(self.lost)['status'], 'stopped')
        # the chat gets no `AP resume`: it would start a new session with no stop
        self.assertNotIn(f'AP resume {self.lost}', [i.get('command') for i in items])
        [blocked] = [i for i in items if i['action'] == 'blocked']
        self.assertIn('stop request', blocked['why'])

    def test_a_session_that_runs_again_is_not_ended(self):
        # a resume went on between the check of the repair and `end_replaced`: its runner stays
        with mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.state)}), \
                mock.patch.object(common, 'session_active', return_value=True), \
                mock.patch.object(control, 'stop_orphan_runner') as stop:
            with self.assertRaises(flows.FlowError):
                control.end_replaced(self.lost, decidelegacy.ENDED)
        stop.assert_not_called()
        self.assertNotEqual(self.status(self.lost)['status'], 'stopped')

    def test_the_repair_holds_the_move_lock_of_each_session_of_the_chain(self):
        # the watchdog decides a restart under the move lock of a session, and reads its resume
        # journal there: the repair closes that journal only under the same lock
        taken = []
        real = common.file_lock

        def record(path, *args, **kwargs):
            taken.append(Path(path))
            return real(path, *args, **kwargs)

        sdir = self.state / 'sessions' / self.lost
        newer = self.state / 'sessions' / '20261216-130000-decide-0001'
        meta = common.read_json(sdir / 'session.json')
        common.write_json(newer / 'session.json', dict(meta, restore_from=self.lost))
        common.write_json(newer / 'state.json', {'status': 'stopped'})
        common.write_json(sdir / 'state.json', dict(common.read_json(sdir / 'state.json'),
                                                    status='stopped'))
        journal = sdir / 'ops' / 'resume.json'
        common.write_json(journal, {'data': {'session': newer.name}})
        with mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.state)}), \
                mock.patch.object(common, 'file_lock', record), \
                mock.patch.object(control, 'stop_orphan_runner'):
            control.end_replaced(self.lost, decidelegacy.ENDED)
        self.assertIn(sdir / 'move.lock', taken)  # the old session is ended: it counts too
        self.assertFalse(journal.exists())

    def test_a_session_that_no_supervisor_registered_is_marked_so_a_late_one_leaves_it(self):
        sdir = self.state / 'sessions' / self.lost
        common.write_json(sdir / 'state.json', {'status': 'starting'})
        with mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.state)}), \
                mock.patch.object(control, 'stop_orphan_runner'):
            control.end_replaced(self.lost, decidelegacy.ENDED)
            self.assertEqual(self.status(self.lost)['status'], 'stopped')
            self.assertEqual(self.status(self.lost)['last_error'], decidelegacy.ENDED)
            sup = Supervisor(sdir)
            self.addCleanup(sup.log.close)
            self.assertFalse(sup.register())  # it writes nothing: the replacement runs the job
        self.assertNotIn('pid', self.status(self.lost))

    def test_the_other_flows(self):
        self.ap('flow', 'recover', '--flow', self.old.active, '--json')
        self.ap('flow', 'recover', '--flow', self.old.finished, '--json')
        self.assert_nothing_changed()


if __name__ == '__main__':
    unittest.main()

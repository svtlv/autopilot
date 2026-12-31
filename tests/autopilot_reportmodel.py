"""A fake report model for a test in one process (`reportmodel`): no `claude`, no supervisor and no
login read. `Model` is a mixin of a test case that has `self.flow`.

    fake_model()     the start (`reportlaunch.new_start`), the launch (`sessions.launch_reserved`) and the
                     stop (`sessionstop.stop`) are fakes; the launch writes the session folder
    model_ends(...)  the model ends: its answer, its state, and the deletes of its supervisor
    model_lost()     the supervisor is gone, with no end

The pid of a live model is a process of the test that only sleeps: a stop that no fake takes never
reaches the test itself. The tests of the real supervisor are in test_autopilot_report_launch.
"""
import os
from pathlib import Path
import subprocess
import sys
from unittest import mock
import uuid

import autopilot_fence  # noqa: F401  (the fences of every autopilot test)
from autopilot_driver import (
    common, flowcmd, flowdone, flows, reportlaunch, reportmodel, sessions, sessionstop)

GONE = 99_999_999  # no system gives a process this pid
ANSWER = 'The flow adds a cache.'
ROUTE = {'host': 'claude', 'model': 'claude-opus-5-6', 'effort': 'high', 'source': 'agrouter',
         'fail': None, 'reason': 'a text of the router'}


class Model:
    def fake_model(self):
        """The switch of the fence is off, and the next `step` starts a fake model."""
        self.launches, self.stops = [], []  # the session ids
        self.refusals, self.stop_errors = [], []  # what the next launches and stops raise
        self.sleeper = None
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(reportlaunch.SWITCH, None)
        for target, name, value in ((reportlaunch, 'no_host', lambda workdir: None),
                                    (reportlaunch, 'new_start', self.new_start),
                                    (sessions, 'launch_reserved', self.launch_model),
                                    (sessionstop, 'stop', self.stop_model),
                                    (flowcmd, 'stop_session', self.stop_by_flow)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    # the fakes ----------------------------------------------------------------------------------

    @staticmethod
    def new_start(flow, workdir, counts):
        target = str(uuid.uuid4())
        return {'command': {'argv': ['/x/claude', '-p', '--session-id', target]}, 'target': target,
                'route': dict(ROUTE)}

    def launch_model(self, sid, kind, target, cli_args, max_restarts, flow, extra):
        if self.refusals:
            raise self.refusals.pop(0)
        self.launches.append(sid)
        folder = common.make_dirs(sessionstop.folder_of(sid))
        common.write_json(folder / 'state.json', {
            'status': 'running', 'pid': self.live_pid(),
            'pid_token': common.process_token(self.live_pid())})
        common.write_json(folder / 'session.json', {
            'kind': kind, 'target': target, 'flow': flow, 'repo': os.getcwd(),
            'created': common.now(), **extra['command'], 'input': extra['input'],
            'timeout_s': extra['timeout_s']})

    def live_pid(self):
        if self.sleeper is None:
            self.sleeper = subprocess.Popen(
                [sys.executable, '-c', 'import time; time.sleep(600)'], start_new_session=True)
            self.addCleanup(self.sleeper.wait)
            self.addCleanup(self.sleeper.kill)
        return self.sleeper.pid

    def stop_model(self, session, why):
        self.stops.append(session)
        if self.stop_errors:
            raise self.stop_errors.pop(0)
        st = self.model_state()
        if st['status'] in sessions.ENDED:
            return sessionstop.ENDED
        if st['pid'] == GONE:  # no supervisor deletes the files
            common.write_json(self.model_folder() / 'state.json', dict(st, status='stopped'))
        else:
            self.model_ends('stopped')
        return sessionstop.STOPPED

    def stop_by_flow(self, sdir, **options):
        """`AP stop` of a session in `flow stop`."""
        if sdir.name == self.explanation().get('session'):
            self.model_ends('stopped')
        return {'session': sdir.name, 'status': 'stopped'}

    # what the model does ------------------------------------------------------------------------

    def model_folder(self):
        return sessionstop.folder_of(self.explanation()['session'])

    def model_state(self):
        return common.read_json(self.model_folder() / 'state.json')

    def model_ends(self, status='done', answer=ANSWER, error=None):
        """The end of the model of the record, with the deletes of its supervisor."""
        folder = self.model_folder()
        meta = common.read_json(folder / 'session.json')
        self.writes(answer)
        reportmodel.remove(Path(meta['input']))
        if status != 'done':
            reportmodel.remove(folder / reportlaunch.ANSWER)
        common.write_json(folder / 'state.json', dict(
            self.model_state(), status=status, **({'last_error': error} if error else {})))

    def writes(self, answer=ANSWER):
        """What the model printed until now."""
        data = answer if isinstance(answer, bytes) else answer.encode('utf-8')
        (self.model_folder() / reportlaunch.ANSWER).write_bytes(data)

    def model_lost(self):
        """The supervisor dies while the model writes, so it deletes nothing."""
        self.writes('half of a')
        common.write_json(self.model_folder() / 'state.json', dict(self.model_state(), pid=GONE))

    # what the test sees -------------------------------------------------------------------------

    def explanation(self):
        """The record in flow.json, {} for none."""
        return (flows.load_flow(self.flow) or {}).get(flowdone.EXPLANATION) or {}

    def left(self):
        """The files with a text of the model that are there: `input`, `answer`, `text`."""
        folder, session = common.flow_dir(self.flow), self.explanation().get('session')
        paths = {'input': folder / reportmodel.INPUT, 'text': folder / reportmodel.TEXT}
        if session:
            paths['answer'] = sessionstop.folder_of(session) / reportlaunch.ANSWER
        return {name for name, path in paths.items() if path.exists()}

    def text(self):
        return (common.flow_dir(self.flow) / reportmodel.TEXT).read_text(encoding='utf-8')

    def assert_none(self, reason):
        """No explanation, with its reason, and no file of the model."""
        rec = self.explanation()
        self.assertEqual((rec['state'], rec['reason'], self.left()), ('none', reason, set()))

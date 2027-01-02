"""The run of one model with no runner: a decision model (Story 10) or a report model.

A session of kind `decide` or `report` (decidelaunch) runs no ralphex runner. `SupervisorCore.run`
gives it to `run_model`: one attempt of a headless `claude -p` or `codex exec`, with no restart loop
and no prompt scan. While the model runs, the supervisor reads the inbox (a stop, an account switch)
and runs the loss checks, and it stops the model after `timeout_s` of the meta. A decision model can
change files of its story, so the supervisor also runs the overlap check (progress.py).

    exit code 0     done
    other end       failed, with fixed error text: `exit code N`, `timeout`, `start failed` or
                    `managed`; never a line of the model
    a stop          stopped
    a switch        no end status: the account switch starts the session again (restore.py)

The events are `decision-start` and `decision-end`: routine in `grouped`, no line for the owner
chat.

|                 | decision model (`run_decide`)       | report model (`run_report`)               |
|-----------------|-------------------------------------|-------------------------------------------|
| Folder          | the repository                      | a new empty folder, removed after the run |
| Environment     | the real state folder: it runs the  | `reportlaunch.environment`: no variable   |
|                 | driver commands of its job on the   | of autopilot, and no folder of the        |
|                 | flow                                | repository in `PATH`                      |
| Standard input  | none: it reads its job file         | the file `input` of the meta              |
| Standard output | output.log                          | answer.txt in the session folder          |
| Standard error  | output.log                          | nowhere: it can hold a secret             |

Note: the output of a report model is not clean yet, so output.log gets only fixed lines about it.

The input file and `answer.txt` stay only while the driver needs them. Before the supervisor saves the
end status of a report model, it deletes the input file. It also deletes `answer.txt` when the exit
code is not 0. The rest is the work of `reportmodel`.
"""
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import time

from .. import common, decidelaunch, hostenv, reportlaunch, retry, routing
from ..common import command_kwargs, now


def decision_timeout(meta):
    """The time limit of one start, in seconds: `timeout_s` of the meta, else the shipped
    `decision_wait`."""
    try:
        value = float(meta.get('timeout_s') or 0)
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else float(retry.SHIPPED['decision']['wait'])


class DecisionMixin:
    """The one attempt of a decision model or a report model."""

    def run_model(self):
        """One attempt of the model of this session, to its end status."""
        return self.run_report() if decidelaunch.is_report(self.meta) else self.run_decide()

    def decide_env(self):
        """The environment of the model: no host session variable and no session of this
        supervisor, with the real state folder and the team chat. A problem of the chat gives a
        line in the log, and the model starts with no bus."""
        env = hostenv.clean_env()
        env['AUTOPILOT_STATE_DIR'] = str(common.state_root())
        env.pop('AUTOPILOT_SESSION', None)
        env.update(NO_COLOR='1', PYTHONUTF8='1', AUTOPILOT_PYTHON=sys.executable)
        env[hostenv.DECISION_ENV] = '1'
        try:
            self.add_chat(env)
        except OSError as exc:
            self.bus_fault(exc)
        return env

    def run_decide(self):
        """One attempt of a decision model."""
        return self.one_attempt(self.meta['repo'], self.decide_env(), contextlib.nullcontext(
            {'stdin': subprocess.DEVNULL, 'stdout': self.log, 'stderr': subprocess.STDOUT}))

    def run_report(self):
        """One attempt of a report model. The check of the administrator settings comes again here:
        a kill of the conductor can put hours between its check and this start."""
        env = reportlaunch.environment(routing.clean_machine(self.meta['repo']))
        if reportlaunch.managed(self.meta['argv'][0], env):
            return self.end_decision('failed', reportlaunch.MANAGED)
        folder = tempfile.mkdtemp(prefix='ap-report-')
        try:
            return self.one_attempt(folder, env, self.report_streams())
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    @contextlib.contextmanager
    def report_streams(self):
        """The streams of a report model."""
        given_path, answer_path = self.meta.get('input') or '', self.sdir / reportlaunch.ANSWER
        with open(given_path, 'rb') as given, \
                open(answer_path, 'wb', opener=reportlaunch.private) as answer:
            yield {'stdin': given, 'stdout': answer, 'stderr': subprocess.DEVNULL}

    def start_decision(self, folder, env, streams):
        """Start the model in folder; False when it cannot start. streams: a context that gives its
        standard streams, open until the start."""
        kwargs = {} if common.WINDOWS else {'start_new_session': True}
        if common.WINDOWS:  # no console window: a closed window would stop the model
            kwargs['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP | common.CREATE_NO_WINDOW
        what = 'report' if decidelaunch.is_report(self.meta) else 'decision'
        self.log.write(f"\n===== autopilot {what} model "
                       f"{time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
        self.log.flush()
        # marked before the start: a kill before the pid is saved makes a resume look for it
        self.state.update(attempt=1, child_pid=None, child_token=None, spawning=True)
        self.save()
        try:
            with streams as pipes:
                self.proc = subprocess.Popen(**command_kwargs(list(self.meta['argv'])), cwd=folder,
                                             env=env, **pipes, **kwargs)
        except OSError:
            self.state['spawning'] = False
            return False
        self.state.update(child_pid=self.proc.pid, spawning=False, status='running',
                          child_token=common.process_token(self.proc.pid))
        self.save()  # at once: a kill from here on leaves a recorded child that a resume stops
        return True

    def one_attempt(self, folder, env, streams):
        """Start the model and wait for its end or its time limit."""
        if not self.start_decision(folder, env, streams):
            return self.end_decision('failed', 'start failed')
        self.event('decision-start', decision=self.model_name(), attempt=1)
        deadline, timed_out = now() + decision_timeout(self.meta), False
        while self.proc.poll() is None:
            if self.check_loss():
                break
            self.process_inbox()  # a stop or a switch stops the model (kill_child)
            if self.stop_requested or self.switching:
                break
            if now() >= deadline:
                timed_out = True
                self.kill_child()
                break
            self.check_overlap()
            time.sleep(0.2)
        self.kill_child()  # a loss, a stop or a switch: the model must not run on
        rc = self.proc.poll()
        if self.check_loss(force=True, ended=rc == 0):
            return None  # survive reported the loss
        self.check_overlap(force=True)  # before the end status: then the conductor goes on
        self.state['exit_code'] = rc
        if self.stop_requested:
            return self.end_decision('stopped', None)
        if self.switching:
            return None  # no end status: the session starts again on the new account
        if timed_out or rc is None:
            return self.end_decision('failed', 'timeout')
        if rc == 0:
            return self.end_decision('done', None)
        return self.end_decision('failed', f'exit code {rc}')

    def end_decision(self, status, error):
        """Write the end status and the `decision-end` event (fixed text only)."""
        if decidelaunch.is_report(self.meta):
            self.delete_texts(status)  # first: with this status, nobody looks for them again
        self.state.update(status=status, waiting=None, ended=now())
        if error:
            self.state['last_error'] = error
            if decidelaunch.is_report(self.meta):  # its own output is not in the log
                self.log.write(f'===== {error} =====\n')
                self.log.flush()
        self.event('decision-end', decision=self.model_name(), status=status,
                   **({'error': error} if error else {}))

    def delete_texts(self, status):
        """Delete what holds text that is not clean, and that nobody reads after this end."""
        answer = [] if status == 'done' else [self.sdir / reportlaunch.ANSWER]
        for path in (self.meta.get('input'), *answer):
            with contextlib.suppress(OSError):
                os.unlink(path or '')

    def model_name(self):
        """What the events name: the ref of the decision, or `report`."""
        return self.meta.get('decision') or self.meta.get('kind')

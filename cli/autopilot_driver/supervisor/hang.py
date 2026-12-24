"""End an agent process that hangs, so the run goes on.

The attempt loop calls `check_agent` each few seconds:

    a prompt is open, or the runner waits on a usage limit ─► no check
    output and transcripts quiet for `agent_exit_wait` ─► one look at the process table (agentproc)
        works    nothing
        ended    the session is over: end the agent process only
        silent   no sign of work for `agent_wait`: end the agent and each process below it

The waits for a login and for the network are between two attempts, so nothing checks in them. A
look can take some seconds, and this loop also serves the prompts: so looks are LOOK_S apart. The time
that the machine slept does not count.

The runner gets no signal. It goes on with its next section, or it exits because its agent did, and
then it starts again at once. The end of the agent used one try of the session (the category `hang`),
so this exit uses none. With no try left the agent ends all the same, and the exit of the runner
then ends the session: `failed`, with a problem record of the class `agent`.
"""
import os
import signal
import time

from .. import agentproc, common, procinfo, retry
from ..common import log_decision, now

LOOK_S = 60  # the longest time between two looks at the process table
SLEEP_S = 120  # a longer time between two checks: the machine slept
GRACE_S = 5  # from SIGTERM to SIGKILL
CATEGORY = 'hang'  # of the try that an end uses


def end_processes(tokens):
    """End the processes of {pid: start token}, each one alone: SIGTERM, then SIGKILL for one that
    lives on. A process with another token gets no signal: its pid belongs to another one now."""
    def same(pid):
        return procinfo.process_token(pid) == tokens[pid]

    if common.WINDOWS:
        pids = [part for pid in tokens if same(pid) for part in ('/PID', str(pid))]
        if pids:
            common.run_quiet(['taskkill', '/F', *pids])
        return
    for pid in tokens:
        if same(pid):
            send(pid, signal.SIGTERM)
    end = time.monotonic() + GRACE_S
    while time.monotonic() < end and any(common.pid_alive(pid) for pid in tokens):
        time.sleep(0.1)
    for pid in tokens:
        if same(pid):
            send(pid, signal.SIGKILL)


def send(pid, sig):
    try:
        os.kill(pid, sig)
    except OSError:
        pass  # it ended already


class HangMixin:
    """Find an agent process that hangs, end it, and go on with the run."""

    def watch_agent(self):
        """A new attempt: nothing is known about its agent."""
        self.quiet_from = self.agent_checked = now()  # the quiet time starts here at the earliest
        self.next_look = 0
        self.sleeps = []  # (start, end) of each sleep of the machine
        self.hang = None  # the agent that this attempt ended (end_agent)

    def slept(self, since):
        """The seconds that the machine slept after `since`: none after a new sign of work."""
        return sum(end - max(start, since) for start, end in self.sleeps if end > since)

    def hang_wait(self, step):
        """The seconds of `<step>_wait` now, for the steps `agent` and `agent_exit`."""
        fixed = os.environ.get(f'AUTOPILOT_{step.upper()}_WAIT_S')  # test-only: below 1 minute
        return int(fixed) if fixed else self.wait_limit(step)

    def check_agent(self):
        """End the agent process of the runner when it hangs."""
        clock, checked = now(), self.agent_checked
        self.agent_checked = clock
        if clock - checked > SLEEP_S:
            self.sleeps.append((checked, clock))
        limit = self.state.get('limit') or {}  # it stays open while a retry of the runner works
        if self.state.get('waiting') or clock < (limit.get('next_retry_at') or 0):
            self.quiet_from = clock
            return
        if clock < self.next_look:
            return
        exit_wait, silent_wait = self.hang_wait('agent_exit'), self.hang_wait('agent')
        self.next_look = clock + min(LOOK_S, exit_wait / 10)
        output, step = max(self.last_output, self.quiet_from), self.step
        folders = agentproc.run_folders(self.meta, self.run_cwd, self.state.get('resumed_in'))
        since = (step['at'] if step else self.quiet_from) - agentproc.SLACK_S
        if agentproc.quiet(folders, output, since, self.slept, min(exit_wait, silent_wait), clock):
            found = agentproc.look(self.proc.pid, folders, output, self.slept, exit_wait,
                                   silent_wait, now())  # after the search: `ps` counts from now
            if self.last_output > output:
                return  # the runner printed during the look: the output reader is another thread
            if found.case == agentproc.ENDED:
                self.end_agent(found.agent, (), 'did not exit after its session',
                               'agent_exit_wait', exit_wait)
            elif found.case == agentproc.SILENT:
                self.end_agent(found.agent, found.below, 'gave no sign of work',
                               'agent_wait', silent_wait)

    def end_agent(self, agent, below, what, key, waited):
        """End the agent process and the ones `below` it, count one try and say it once."""
        # the look took time: a process that ended since then can have left its pid to another one
        if procinfo.process_token(agent.pid) != agent.token:
            return  # it ended just now
        again = self.hang and self.hang['agent'] == (agent.pid, agent.token)
        if not again:
            # before the signal: a section that comes after it shows that the runner goes on
            self.hang = {'agent': (agent.pid, agent.token), 'sections': self.sections(),
                         'error': f'the {agent.name} process {what}'}
        end_processes({p.pid: p.token for p in (agent, *below) if p.token})
        if again:
            return
        self.state['restarts'].append({'t': time.strftime('%H:%M:%S'), 'at': now(),
                                       'error': self.hang['error'], 'category': CATEGORY,
                                       'exit_code': None})
        used, most = self.tries_used(), retry.restart_limit(self.meta)
        log_decision(self.sdir, kind='recovery', by='autopilot',
                     text=f"ended the {agent.name} process{' and its commands' if below else ''}: "
                          f'it {what} ('
                          + (f'restart {used} of {most})' if used <= most else 'no restart is left)'),
                     reason=f'no output and no new transcript entry for '
                            f'{retry.show(key, waited)} ({key})')
        self.event('agent-ended', tool=agent.name, what=what, commands=len(below), restart=used,
                   max_restarts=most)

    def exit_after_hang(self):
        """True when the runner exited because its agent was ended: no section came after it."""
        return self.hang is not None and self.hang['sections'] == self.sections()

    def go_on_after_hang(self, code):
        """The runner exited with `code` because its agent was ended. True to start it again: the
        try is counted already. With no try left, the session failed."""
        error, most = self.hang['error'], retry.restart_limit(self.meta)
        self.state['last_error'] = error
        if self.tries_used() <= most:
            return True
        reason = f'restart limit reached ({most})'
        self.write_problem('agent', f'{error}; {reason}', f'AP resume {self.sdir.name}', [
            entry['at'] for entry in self.state['restarts'] if entry['category'] == CATEGORY])
        self.state['status'] = 'failed'
        log_decision(self.sdir, kind='recovery', by='autopilot',
                     text=f'stopped restarting: {reason}', reason=error)
        self.event('failed', error=error, category=CATEGORY, reason=reason, exit_code=code)
        return False

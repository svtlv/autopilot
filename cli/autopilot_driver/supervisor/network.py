"""The wait of a run whose CLI lost its network.

A restart cannot help such a run, so the wait spends none. It pauses, checks the network, and
starts the same runner command again when the check passes: the runner goes on at its step. The
check can be wrong, so the runner also gets a try each TRY_S. After `network_wait` of `[limits]`
the run is `failed` with the category `network` (waits.py). A stop, a switch of the chat account
and a lost worktree end the wait with no new runner of this supervisor.

`state.json` `network` is `{tool, since, slept, pauses, done, started}`, from the first network
error until the work makes progress or the CLI gets an answer of its API (`note_progress`). So a
runner that starts and fails again on the network goes on with the same wait: one event `network`,
one end. `slept` is the time that the machine slept in the pauses: it does not count. The next
supervisor of a lost one keeps the record (restore.py).
"""
from .. import netwait
from ..common import log_decision, now

FIRST_PAUSE_S, LONGEST_PAUSE_S = 30, 5 * 60
TRY_S = 30 * 60
SLEEP_S = 120  # a pause that takes this much longer: the machine slept
# the events that show progress; a second section of one attempt shows it too. A usage limit, a
# refused login and a prompt show that the API answers: their waits are no part of this one
PROGRESS = ('task-done', 'task-waiting', 'commit', 'done', 'limit', 'login', 'waiting')


class NetworkMixin:
    """Wait for the network, with no restart spent, and go on when it is back."""

    def wait_out_network(self, tool):
        """The runner failed because the CLI of `tool` lost its network: wait. True to start the
        runner again."""
        done = (self.state.get('tasks') or {}).get('done')
        record = self.state.get('network')
        if record and record['done'] != done:
            self.end_network()  # boxes were ticked since then: this is another loss
            record = None
        self.state['status'] = 'restarting'
        self.note_loss('network')
        if record:
            record['tool'] = tool
            if self.wait_over('network', record['slept']):
                return self.give_up_network()
        else:
            self.state['network'] = {'tool': tool, 'since': now(), 'slept': 0, 'pauses': 0,
                                     'done': done, 'started': None}
            log_decision(self.sdir, kind='recovery', by='autopilot',
                         text='waiting for the network; no restart is used',
                         reason=netwait.error_text(tool))
            self.event('network', tool=tool)
        return self.network_pause()

    def wait_restored_network(self):
        """Before the first start: go on with the wait of a lost supervisor. True to start."""
        record = self.state.get('network')
        if not record:
            return True
        if netwait.online(netwait.api_url(record['tool'])):
            record['started'] = now()
            return True
        self.state['status'] = 'restarting'
        return self.network_pause()

    def network_pause(self):
        """Pause until the runner gets its next try: True to start it, False when this supervisor
        starts no new one (the end of the wait, a stop, a switch of the account, a loss)."""
        record, tried = self.state['network'], now()
        while True:
            delay = min(FIRST_PAUSE_S * 2 ** record['pauses'], LONGEST_PAUSE_S)
            began = now()
            delay = max(0, min(delay, self.wait_end('network') + record['slept'] - began))
            self.state['next_attempt_at'] = began + delay
            self.save()
            if not self.sleep_interruptible(delay):
                return False
            slept = now() - began - delay
            if slept > SLEEP_S:  # the machine is awake again: the network can be back soon
                record.update(slept=record['slept'] + slept, pauses=0)
                tried = now()
            else:
                record['pauses'] += 1
            if netwait.online(netwait.api_url(record['tool'])):
                break
            if self.wait_over('network', record['slept']):
                return self.give_up_network()
            if now() - tried >= TRY_S:
                break
        record['started'] = now()
        self.save()
        return True

    def give_up_network(self):
        """The wait took too long: the run failed. False."""
        return self.end_wait('network', netwait.error_text(self.state['network']['tool']),
                             self.no_return('network', 'network'),
                             f'AP resume {self.sdir.name}')

    def note_progress(self, kind):
        """An event of this kind comes now: the wait is over when it shows progress."""
        if self.state.get('network') and (
                kind in PROGRESS or (kind == 'section' and self.past_loss('network'))):
            self.end_network()

    def end_network(self):
        """The network is back and the work goes on: say it once."""
        with self.state_lock:  # the output reader can get here too
            record = self.state.pop('network', None)
            self.forget_loss('network')
        if not record:
            return
        minutes = round(((record['started'] or now()) - record['since']) / 60)
        log_decision(self.sdir, kind='recovery', by='autopilot',
                     text='continued the run after the lost network',
                     reason=f'the network is back after {minutes} min')
        self.event('network-restored', tool=record['tool'], minutes=minutes)

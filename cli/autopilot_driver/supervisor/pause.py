"""The stop of a session for `flow pause`.

A pause message of the inbox sets `state.json` `stop_after` to `pause` (prompts.py). The runner
stops after its current task, like a queued stop (`core.safe_point`), and at once when it waits:
for an answer of a prompt, for a usage limit, a login or the network, or for a restart. A runner
that waits does no work.

A session that a pause ends has `paused` and `stopped_after`, so a batch of change requests sees a
stop after a task. It keeps `held_prompt`, the record of the prompt that was open (its prompt key),
`restored_prompt`, when the runner did not ask it again, and `login`, the login pause, whose
question stays open (`loginwait.waiters`).
"""
from ..common import now
from ..flows import HELD_STATES, load_flow

PAUSE = 'pause'  # the value of `stop_after` for the queued stop of a pause
PAUSE_WAIT = 'the pause'  # `stopped_after` of a session that a pause ended while it waited


class PauseMixin:
    """Stop a runner that a pause holds, and keep what it waited on."""

    def queue_stop(self, stop, pause):
        """The new `stop_after` of a `stop_after_task` message. A pause stays a pause: a later
        stop after the task does not let the runner wait."""
        queued = self.state.get('stop_after')
        self.state['stop_after'] = stop and (PAUSE if pause or queued == PAUSE else True)

    def drop_old_pause(self):
        """A restored session of a flow that is not held: the pause is over."""
        flow = self.meta.get('flow')
        if self.state.get('stop_after') == PAUSE \
                and (load_flow(flow) or {}).get('state') not in HELD_STATES:
            del self.state['stop_after']

    def runner_waits(self):
        """True while the runner does no work: it has an open prompt, or it waits in place for a
        usage limit."""
        limit = self.state.get('limit') or {}
        return bool(self.state.get('waiting')) or (  # a restored limit is the one of another runner
            limit.get('handled_by') == 'ralphex' and not self.limit_kept
            and now() < limit.get('next_retry_at', 0))

    def pause_stop(self, where=PAUSE_WAIT):
        """Stop now when a pause waits for it; True then. where: what the stop came after."""
        if self.state.get('stop_after') != PAUSE or self.stop_requested:
            return False
        self.stop_requested = True
        self.state.update(paused=True, stopped_after=where)
        prompt = self.state.get('waiting')
        if prompt and not prompt.get('login'):  # a login pause asks its own prompt again
            self.state['held_prompt'] = prompt
        self.kill_child()
        return True

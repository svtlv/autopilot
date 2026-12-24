"""The end of a long wait of a session: for a usage limit, a login or the network.

`state.json` `lost` is `{usage|login|network: since}`, the time of the first loss. It stays while
the same loss comes again, and the next supervisor of a lost one keeps it (restore.py). So the
wait has one end, `<kind>_wait` of `[limits]` after that time. The entry goes when the work goes
on:

    usage, login   a prompt of the runner, a second section of one attempt, a finished task, a
                   commit or the end of the run (WORK)
    network        the signs of network.py: it also ends at an answer of the API

The start of a runner, its first section and one more error of the same kind say nothing. A section
counts only past the point of the loss: `state.json` `lost_at` holds the number of sections that the
attempt had then. An earlier section can be the work of another tool, so an attempt that fails at
its second section again keeps the first time.

After the end, the session is `failed` with the kind as its category (`limit` for usage). A wait for
a usage limit also ends at once when the limit resets after this end (limits.py). A session of a
flow writes a problem record too: class = the kind, subject = the story, `design` or `flow`, cause =
the session. The next session of this subject that ends `done` solves it. The record of an agent
process that hangs (hang.py) has the class `agent` and the same rules.

`self.lost` is another thing: a lost state folder or worktree (survive.py).
"""
import contextlib

from .. import retry, simplestory
from ..common import clean_line, log_decision, now
from ..events import DESIGN_MODES
from ..flows import load_flow
from ..patterns import SECTION_RE

KINDS = ('usage', 'login', 'network')
PROBLEMS = (*KINDS, 'agent')  # the classes of the records that `solve_waits` closes
CATEGORIES = {'usage': 'limit'}  # of a kind whose failure has another name
# the events that show work after a usage limit or a login pause; a second section of one attempt
# shows it too. A prompt counts when it is not the one of the login pause itself
WORK = ('task-done', 'task-waiting', 'commit', 'done', 'waiting')


class WaitsMixin:
    """Keep the time of each first loss, and end a wait that takes too long."""

    def note_loss(self, kind):
        """This kind of loss came now: an earlier time of the same loss stays. The `since` of a
        limit episode is no such time: the episode can stay open while the work goes on."""
        with self.state_lock:
            lost = self.state.setdefault('lost', {})
            if kind not in lost:
                lost[kind] = now()
                self.state.setdefault('lost_at', {})[kind] = self.sections()

    def forget_loss(self, *kinds):
        """These losses are over: the next one has its own time."""
        with self.state_lock:  # the output reader can get here too
            lost = {kind: since for kind, since in (self.state.get('lost') or {}).items()
                    if kind not in kinds}
            if lost:
                self.state['lost'] = lost
            else:
                self.state.pop('lost', None)

    def note_work(self, kind, prompt=None):
        """An event of this kind comes now, with its prompt: each loss that it ends goes."""
        self.note_progress(kind)
        for loss in ('usage', 'login'):
            if (kind in WORK and not (prompt or {}).get('login')) \
                    or (kind == 'section' and self.past_loss(loss)):
                self.forget_loss(loss)

    def sections(self):
        """The number of sections that the runner started in this attempt."""
        return len([1 for line in self.buf.splitlines() if SECTION_RE.match(clean_line(line))])

    def past_loss(self, kind):
        """True when the attempt came past the point of this loss: to a second section at least (the
        first one starts with no answer of the API too), and to a later one than the loss had."""
        seen = self.sections()
        return seen >= 2 and seen > (self.state.get('lost_at') or {}).get(kind, 0)

    def wait_limit(self, kind):
        """The seconds of `<kind>_wait` now: the config can change while the wait lasts."""
        flow = self.meta.get('flow')
        return retry.lookup(kind, 'wait', retry.repo_of(flow, self.meta), flow)[0]

    def wait_end(self, kind):
        """The time at which the wait since the first loss ends."""
        with self.state_lock:
            self.note_loss(kind)  # a late line of the old runner can have ended the loss
            since = self.state['lost'][kind]
        return since + self.wait_limit(kind)

    def wait_over(self, kind, slept=0):
        """True when the wait since the first loss is at its end; slept: the seconds of it that
        do not count."""
        return now() - slept >= self.wait_end(kind)

    def no_return(self, kind, what):
        """The reason of an end: `what` did not come back in the time of the wait."""
        return f"no {what} for {retry.show(f'{kind}_wait', self.wait_limit(kind))}"

    def end_wait(self, kind, error, reason, action, **about):
        """The wait took too long: the session failed. False, so no runner starts.

        action: the one action of the owner; about: more fields of the event.
        """
        category = CATEGORIES.get(kind, kind)
        # first, so a kill before the end status loses nothing: the next supervisor writes no
        # second record for the same wait
        self.write_problem(kind, reason, action, [self.state['lost'][kind]])
        self.state.update(status='failed', last_error=error)
        log_decision(self.sdir, kind='recovery', by='autopilot',
                     text=f'stopped waiting for the {category}: {reason}', reason=error)
        self.event('failed', error=error, category=category, reason=reason, **about)
        return False

    def wait_subject(self, info):
        """The subject of a problem of this session: the id of its story, `design` or `flow`."""
        if self.meta.get('mode') in DESIGN_MODES:
            return 'design'
        return simplestory.story_of(info, self.meta) or 'flow'

    def write_problem(self, kind, reason, action, tries):
        """The open problem of a wait that ended, or of an agent that hung (hang.py); none for a
        session with no flow. tries: the time of each try, or of the first loss."""
        flow = self.meta.get('flow')
        info = load_flow(flow)
        if info is None:
            return
        try:
            retry.problem(flow, kind, self.wait_subject(info), self.sdir.name, reason, tries=tries,
                          skipped=f'the rest of session {self.sdir.name}', action=action)
        except (OSError, ValueError) as exc:  # a busy flow log never stops the end of a run
            self.event('error', line=f'could not write the problem record: {exc}')

    def solve_waits(self):
        """This session is done: the open problems that such a session writes are solved, for its
        subject."""
        flow = self.meta.get('flow')
        info = load_flow(flow)
        if info is None:
            return
        with contextlib.suppress(OSError, ValueError):  # a busy flow log never stops a run
            subject = self.wait_subject(info)
            for pid, note in retry.problems(flow).items():
                # a network record of a publish or a merge: only the conductor can solve it
                if note['class'] in PROBLEMS and note['subject'] == subject \
                        and note['state'] == retry.OPEN \
                        and not (note['class'] == 'network'
                                 and note['cause'] in retry.NETWORK_CAUSES):
                    retry.solved(flow, pid, f'session {self.sdir.name}')

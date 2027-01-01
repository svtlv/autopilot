"""The state that a new supervisor takes over from a lost one.

A session is lost when its supervisor died before the session ended. The supervisor that starts
again for it continues with the restart counters, the queued stop, an open wait (for a limit, a
login or the network) with the time of its first loss, and the open prompt. A session that ended
(done, failed, stopped) gives nothing: its queued stop would stop the new run at once, and its
spent restart counter would fail it at once. One exception: a session that a pause ended (`paused`)
gives its `held_prompt`, its `restored_prompt` and its `login` pause, so the new runner asks the
same prompt and the question keeps its id and pending answer (`flow resume`).

A switch of the chat account ends a supervisor with no end status, so its session reads as lost and
gives the same state. Only its limit and its login pause do not count any more, with their times:
they are of the old account.
"""
import contextlib

from .. import account, loginwait, questions
from ..answers import prompt_key
from ..common import flow_dir, log_decision, read_json, read_jsonl
from ..flows import flow_questions, HELD_STATES, load_flow
from ..guard import owner_stopped, WATCHDOG
from ..limits import usage_since
from ..sessions import ENDED, session_lost
from .pause import PAUSE

# the keys of state.json that a new supervisor takes over
RESTORED_KEYS = ('restarts', 'attempt', 'skip_external', 'stop_after', 'review_rounds',
                 'review_revised', 'review_reviewer', 'task_log', 'steps', 'limit',
                 'router_warned', 'login', 'network', 'lost', 'lost_at', 'epic_file',
                 'review_file', 'repo_draft', 'no_review', 'external_over')
# what a new start in the folder of an ended session must not keep
ENDED_KEYS = ('stop_after', 'stopped_after', 'limit', 'restored_prompt', 'router_warned',
              'login', 'network', 'lost', 'lost_at', 'paused', 'held_prompt')
# what a new session takes over from a source that a pause ended
PAUSE_KEPT = ('held_prompt', 'restored_prompt', 'login')
QUEUE_WAIT_S = 10  # how long the runner may wait for the queue lock


class RestoreMixin:
    """Find the state of the lost supervisor, take it over, and say so once."""

    restored_reason = 'its supervisor was lost'  # why the state is taken over

    def prior_state(self):
        """(session id, state) of the lost supervisor that this one continues, or None.

        A supervisor that ran in this folder before is newer than the session it was resumed
        from (`restore_from`): when it is lost its state counts, when it ended nothing does. A
        source that a pause ended gives its prompt and login pause only (`of_pause` in the state).
        """
        if self.state.get('pid'):
            return (self.sdir.name, dict(self.state)) if session_lost(self.state) else None
        source = self.meta.get('restore_from')
        if not source:
            return None
        old = read_json(self.sdir.parent / source / 'state.json', {}) or {}
        if session_lost(old):
            return source, old
        if old.get('status') == 'stopped' and old.get('paused'):
            kept = {key: old[key] for key in PAUSE_KEPT if old.get(key)}
            if kept:
                return source, dict(kept, of_pause=True)
        return None

    def drop_ended_state(self):
        """A session that ended starts again in its own folder: no stop and no wait of its past."""
        if self.state.get('status') in ENDED:
            for key in ENDED_KEYS:
                self.state.pop(key, None)

    def drop_old_stop(self, session):
        """A restored session of a flow that is not held: the pause is over, and so is the
        `flow stop --after-task` that session got (`halt.sessions`). A stop of the owner for that
        session stays."""
        stop = self.state.get('stop_after')
        info = (load_flow(self.meta.get('flow')) or {}) if stop else {}
        if not stop or info.get('state') in HELD_STATES:
            return
        halted = session in ((info.get('halt') or {}).get('sessions') or ())
        if stop == PAUSE or halted and not owner_stopped(self.sdir.parent / session):
            del self.state['stop_after']

    def restore_state(self, session, prior):
        """Take the state over, in memory only: register() saves it with the new pid, so a kill
        loses nothing, and a supervisor that may not run the session writes nothing. The run
        logs it (report_restored)."""
        for key in RESTORED_KEYS:
            if prior.get(key) is not None:
                self.state[key] = prior[key]
        limit = self.state.get('limit') or {}
        if limit.pop('reset_open', False):  # nothing took it: it can be a quote of the agent
            limit.pop('resets_at', None)
            limit.pop('resets', None)
        self.drop_old_stop(session)
        if prior.get('of_pause'):
            self.restored_reason = 'its run was paused'
        for key in ('limit', 'login'):  # each one names its tool
            if self.other_account(session, prior.get(key)):
                dropped = self.state.pop(key, None)
                if key == 'login':  # report_restored takes its question back
                    self.dropped_login = dropped
        if not prior.get('of_pause'):  # a wait after a pause starts again
            self.restore_losses(session, prior)
        waiting = prior.get('waiting') or prior.get('held_prompt')
        if (waiting or {}).get('login'):
            waiting = None  # the prompt of a login pause: the pause asks again (login.py)
        prompt = prior.get('restored_prompt')  # not asked again yet when that one was lost too
        if waiting:
            flow = self.meta.get('flow')
            queued = flow_questions(flow) if load_flow(flow) else []
            found = questions.prompt_question(queued, session, waiting)
            prompt = {'key': prompt_key(waiting), 'prompt_id': waiting.get('id'),
                      'qid': (found or {}).get('qid')}
            if (waiting.get('review') or {}).get('step') == 'pick':
                # the new runner asks for this reviewer again: the same round, counted once
                self.state['review_rounds'] = max(0, self.state.get('review_rounds', 0) - 1)
        self.state['waiting'] = None
        if prompt:
            self.state['restored_prompt'] = prompt
        self.restored = session

    def restore_losses(self, session, prior):
        """The time of each first loss stays: a loss of another account does not count. A CLI
        before `lost` kept the times only in the records of its waits."""
        lost = {key: prior[key]['since'] for key in ('login', 'network') if prior.get(key)}
        lost.update(prior.get('lost') or {})
        since = usage_since(prior)
        if since is not None:
            lost['usage'] = since
        for kind, key in (('usage', 'limit'), ('login', 'login')):
            # with no record of the wait, the loss can be of each tool
            if kind in lost and self.other_account(session, prior.get(key) or {'tool': None}):
                del lost[kind]
        self.state.pop('lost', None)
        if lost:
            self.state['lost'] = lost

    def report_restart(self):
        """One event, and one line in the decision log of the flow, for a watchdog restart."""
        if self.meta.get('restart_by') != WATCHDOG or any(
                e.get('kind') == 'supervisor-restarted'
                for e in read_jsonl(self.sdir / 'events.jsonl')):
            return
        old, flow = self.meta.get('restore_from'), self.meta.get('flow')
        if load_flow(flow) is not None:
            with contextlib.suppress(OSError):  # a busy log of the flow never stops a run
                log_decision(flow_dir(flow), kind='recovery', by='autopilot',
                             text=f'the watchdog restarted session {old} as {self.sdir.name}',
                             reason='its supervisor was lost')
        self.event('supervisor-restarted', old=old, new=self.sdir.name)

    def release_dropped_login(self):
        """The login pause of the old account does not count: take its question back when no
        other session waits for it."""
        flow, qid = self.meta.get('flow'), (self.dropped_login or {}).get('qid')
        if qid and load_flow(flow) is not None:
            with contextlib.suppress(OSError, ValueError):  # a busy queue never stops a run
                loginwait.release(flow, qid, self.sdir.name, 'its run goes on with another account')

    def other_account(self, session, limit):
        """True when this session runs its limited tool on another account than session did."""
        if not limit:
            return False
        old = read_json(self.sdir.parent / session / 'session.json', {}) or {}
        return account.leaves_limit(limit, old.get('account'), self.meta.get('account'))

    def report_restored(self):
        """One decision and one event for a restored state."""
        self.report_restart()
        if not self.restored:
            return
        self.release_dropped_login()
        kept = []
        restarts = len(self.state.get('restarts') or [])
        if restarts:
            kept.append(f"{restarts} restart{'s' if restarts != 1 else ''}")
        rest = self.restored_wait()
        if rest:
            kept.append(f'the limit wait (next try in {max(1, round(rest / 60))} min)')
        if self.state.get('stop_after'):
            kept.append('the queued stop')
        if self.state.get('restored_prompt'):
            kept.append('the open question')
        if self.state.get('login'):
            kept.append('the login pause')
        if self.state.get('network'):
            kept.append('the network wait')
        log_decision(self.sdir, kind='recovery', by='autopilot',
                     text=f'restored state of {self.restored}',
                     reason=self.restored_reason
                            + (f"; kept: {', '.join(kept)}" if kept else ''))
        self.event('restored', session=self.restored, attempt=self.state['attempt'], kept=kept)

    def match_restored(self, prompt):
        """The first prompt of the new runner: the one that the lost session had open, or not."""
        old = self.state.pop('restored_prompt', None)
        if not old:
            return
        about = {'question': old['key'].get('question'), 'qid': old.get('qid')}
        if old['key'] == prompt_key(prompt):
            self.event('prompt-restored', prompt_id=prompt['id'],
                       old_prompt_id=old.get('prompt_id'), **about)
        else:
            self.event('prompt-dropped', prompt_id=old.get('prompt_id'),
                       reason='the new runner asked another question', **about)
        self.settle_question()

    def settle_question(self):
        """The queue check after the first prompt of the new runner (its state is saved): the
        question of the lost session takes the new prompt id and its kept answer goes out, or it
        is stale. No chat and no worker has to look at the queue for this."""
        flow = self.meta.get('flow')
        if load_flow(flow) is None:
            return
        try:
            with questions.queue_lock(flow, wait=QUEUE_WAIT_S):
                questions.sweep(flow)
        except Exception:  # the queue never stops a run: its next call does the check
            pass

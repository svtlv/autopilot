"""Rate-limit episodes: track them in the output, report their end, wait out a limit exit.

A runner that exits on a limit starts again at the reset, with no chat and no model. A runner that
waits in place (`wait_on_limit`) keeps its own retries. Each wait ends at `usage_wait` of
`[limits]` after the first loss (waits.py): then the run is `failed` with the category `limit`, and
`limit.handled_by` is `agent`.

One limit does not wait: the Codex limit of the external review of a run. The run goes on with no
external review when `rule: skip-review` is on, or when the limit is late (`review_skip_reason`).
A rule, `AP skip-review` or a shorter `usage_wait` that comes during a wait of the driver ends the
wait (`skip_in_wait`).
"""
import math
import os
import time

from ..patterns import (
    DIAG_PREFIX_RE, HELP_LINE_RE, LIMIT_ERROR_RE, LIMIT_LINE_RE, LIMIT_WAIT_RE, ROUTER_SKIP_RE,
    STRONG_LIMIT_RE)
from .. import account, flowrules, retry, wakeplan
from ..common import log_decision, now
from ..timing import go_duration
from ..limits import parse_reset
from ..events import model_how, model_label
from ..quotadisk import epoch, iso_text


def episode_account(meta):
    """The account record of an episode: the one of the session, else the one of this process.

    An old session has no record. Its supervisor started from the environment of the chat, so
    the environment of this process still names the account it runs under.
    """
    return (meta or {}).get('account') or account.current()


def reset_margin():
    """The seconds after a reset time before the runner starts; also the shortest such wait."""
    return int(os.environ.get('AUTOPILOT_LIMIT_MIN', 60))


class LimitMixin:
    """One rate-limit episode at a time, from the first limit line to the resumed work."""

    limit_sleep = False  # True while the driver sleeps for a limit: the user can drop the review

    def new_limit(self):
        """A new rate-limit episode, with the model the step ran on when it started."""
        step = self.step or {}
        return {'since': now(), 'retries': 0, 'account': episode_account(self.meta),
                'before': model_label(step['model']) if step.get('model') else None}

    def drop_old_reset(self, limit):
        """A new refusal of this episode: a reset time that passed does not end this limit, also
        inside `reset_margin`. Its `resets` text goes too: no report gives an old time."""
        reset = epoch(limit.get('resets_at'))
        if reset is not None and reset <= now():
            del limit['resets_at']
            limit.pop('resets', None)

    def scan_limit(self, line):
        """Track a rate-limit episode; True when the line belongs to one."""
        limit = self.state.get('limit')
        m = LIMIT_WAIT_RE.match(line)
        if m:
            self.limit_tail, self.limit_kept = 0, False
            wait_s = go_duration(m.group(3)) or 0
            # the router's quota line may have opened the episode: the first wait still counts
            first = not limit or not limit.get('retries')
            limit = limit or self.new_limit()
            self.drop_old_reset(limit)
            limit.pop('reset_open', None)  # this line takes the reset time before it
            limit.update({'pattern': m.group(1), 'tool': m.group(2), 'wait_s': wait_s,
                          'next_retry_at': now() + wait_s, 'handled_by': 'ralphex',
                          'phase': self.state.get('phase')})
            limit['retries'] += 1
            self.state['limit'] = limit
            if first:
                log_decision(self.sdir, kind='recovery', by='ralphex',
                             text=f"waiting on a {limit['tool']} rate limit, retrying every "
                                  f'{wait_s} s', reason=limit['pattern'])
            self.event('limit' if first else 'limit-retry', tool=limit['tool'],
                       pattern=limit['pattern'], wait_s=wait_s, retries=limit['retries'],
                       resets=limit.get('resets'))
            return True
        diag = DIAG_PREFIX_RE.search(line)
        # the runner wraps a diagnostic at the terminal width: "...subscription quota" /
        # "exhausted; routing provider was not called; child CLI was" / "not started"
        tail = bool(limit and self.limit_tail and line and not diag)
        self.limit_tail = self.limit_tail - 1 if tail else 0
        starts = STRONG_LIMIT_RE.search(line) or ROUTER_SKIP_RE.search(line) or (
            diag and LIMIT_LINE_RE.search(line))
        if starts or tail or (limit and LIMIT_LINE_RE.search(line)):
            self.limit_kept = False
            epoch, text = parse_reset(line)
            limit = limit or self.new_limit()
            limit['message'] = (f"{limit.get('message', '')} {line}" if tail else line)[:200]
            if text:
                # open until a runner line or the driver takes it: the agent can quote such a text
                limit.update({'resets': text, 'resets_at': epoch, 'reset_open': True})
            ended = LIMIT_ERROR_RE.match(line)
            if ended:  # a runner that does not wait names the tool in this line only
                self.drop_old_reset(limit)
                limit.pop('reset_open', None)
                limit.update(pattern=ended.group(1), tool=ended.group(2),
                             phase=self.state.get('phase'))
            self.state['limit'] = limit
            if diag:
                self.limit_tail = 3
            self.save()
            return True
        if HELP_LINE_RE.search(line):
            return True
        if limit and line and not self.limit_kept and not self.limit_over:
            return self.end_limit()
        return False

    def end_limit(self):
        """The episode is over: report how long it took and the model the work resumed on.

        False, so the line that ended it is still scanned as normal output."""
        limit = self.state.get('limit') or {}
        self.state['limit'] = None
        self.limit_tail = 0
        if not limit.get('retries'):
            return False  # a limit message without any wait: nothing to report
        minutes = round((now() - limit['since']) / 60)
        step = self.step or {}
        model = step.get('model')
        how = model_how(model, self.setup, step['phase'], step['section'],
                        step.get('selected')) if step else None
        label = model_label(model, how) if step else None
        on = ''
        if label:
            on = f' on {label}' + (f' ({how})' if how else '')
        before = limit.get('before')
        changed = bool(label and before and model and before != model_label(model))
        log_decision(self.sdir, kind='recovery', by='ralphex',
                     text=f'rate limit cleared after {minutes} min, work resumed{on}'
                          + (f' (was {before})' if changed else ''),
                     reason=limit.get('pattern'))
        extra = {}
        if step:
            title = (self.state.get('tasks') or {}).get('current_task') \
                if step['phase'] == 'implementing tasks' else None
            extra = {'section': step['section'], 'phase': step['phase'], 'model': model,
                     'how': how, **({'title': title} if title else {}),
                     **({'before': before} if changed else {})}
            self.record_resumed(step, model, how)
        self.event('limit-cleared', minutes=minutes, retries=limit.get('retries', 0), **extra)
        return False

    def record_resumed(self, step, model, how):
        """Keep the model a step resumed on after a limit in the report's steps and task log."""
        if not model:
            return
        steps = self.state.setdefault('steps', [])
        steps.append({'t': time.strftime('%H:%M:%S'), 'section': step['section'],
                      'phase': step['phase'], 'model': model_label(model, how), 'how': how,
                      'after': 'rate limit'})
        self.state['steps'] = steps[-300:]
        if step['phase'] != 'implementing tasks':
            return
        title = (self.state.get('tasks') or {}).get('current_task')
        entry = self.state['task_log'].get(title) if title else None
        if entry is not None and model_label(model) not in entry['models']:
            entry['models'].append(model_label(model))

    def restored_limit(self):
        """The episode of a limit wait that a lost supervisor had begun, else None.

        Only a wait of autopilot counts: the runner keeps its own wait on a limit it handles."""
        limit = self.state.get('limit') or {}
        return limit if self.restored and limit.get('handled_by') == 'autopilot' else None

    def late_reset(self):
        """The `past_wait` reset of the limit episode of a lost supervisor, else None: a new runner
        could not come through before the end of `usage_wait`. An episode with no wait on record
        counts too: the watchdog does not wait for such a reset. It must name its tool, as only a
        whole runner line does: other limit words can be a quote of the agent."""
        limit = (self.state.get('limit') or {}) if self.restored else {}
        confirmed = limit.get('handled_by') or limit.get('tool')
        return self.past_wait(limit) if confirmed else None

    def past_wait(self, limit):
        """The known reset of this episode when it is after the end of `usage_wait`, else None."""
        reset = self.reset_ahead(limit) if limit else None
        return reset if reset is not None and reset > self.wait_end('usage') else None

    def restored_wait(self):
        """Seconds left of a restored limit wait; 0 for none, also for a `late_reset`."""
        limit = self.restored_limit()
        if limit is None or self.late_reset() is not None:
            return 0
        retry_at = limit.get('next_retry_at') or 0
        if retry_at > now():
            # an older CLI or a longer `usage_wait` can set a retry time past the end of the wait
            end = self.wait_end('usage') + reset_margin()
            retry_at = limit['next_retry_at'] = min(retry_at, end)
        return max(0, retry_at - now())

    def wait_restored_limit(self):
        """Before the first start: wait the rest of a restored limit wait, to the same retry time.
        That time is never later than the margin after the end of `usage_wait`.

        A retry time in the past starts the runner at once. False when a stop arrived, and for a
        `late_reset`: then the run failed. A limit that skips the external review waits no more,
        also when the lost runner waited in place: a new one would call the reviewer again."""
        reset = self.late_reset()
        limit = self.state.get('limit') if self.restored else None
        if limit and flowrules.review_limit(self.meta, limit):
            ahead = self.reset_ahead(limit)
            # a reset of the lost wait that came: the reviewer can be free, so the runner tries it
            passed = ahead is None and self.reset_came(limit)
            reason = None if passed else self.review_skip_reason(limit, self.late_limit(ahead))
            if reason:
                self.skip_limited_review(limit, reason)
                self.event('review-skipped', how='restart without external review')
                return True
        if reset is not None:
            err = limit.get('message') or limit.get('pattern') \
                or self.state.get('last_error') or 'usage limit'
            return self.give_up_limit(limit, err, reset)
        rest = self.restored_wait()
        self.disk_looked = None  # that look was for the restore: the next refusal has its own
        if not rest:
            return True
        self.state['status'] = 'restarting'
        self.state['next_attempt_at'] = self.state['limit']['next_retry_at']
        self.save()
        return self.sleep_for_limit(rest)

    def reset_ahead(self, limit):
        """The reset time of this episode while it is still to come, else None.

        With no time in the output (none, or a text such as `resets 3pm`), or with one that
        passed, the record of the CLI on disk gives it: one look for each refusal, and the
        episode keeps the time.
        """
        margin, reset = reset_margin(), epoch(limit.get('resets_at'))
        if reset is not None and reset + margin > now():
            return reset
        refusal = limit['since'], limit.get('retries')
        if refusal == self.disk_looked:
            return None
        self.disk_looked = refusal
        reset = wakeplan.disk_reset(self.meta, limit, now())
        if reset is not None:
            limit.update(resets_at=reset, resets=iso_text(reset))
            limit.pop('reset_open', None)  # the record of the CLI itself
        return reset

    def reset_came(self, limit):
        """True when the reset time of this episode, which `reset_ahead` gives no more, came. A
        check of the driver with no known reset does not count: its episode can hold an old time.
        """
        check = limit.get('handled_by') == 'autopilot' \
            and any(entry['category'] == 'limit' for entry in self.state['restarts'][-1:])
        return not check and epoch(limit.get('resets_at')) is not None

    def late_limit(self, reset):
        """True when the limit takes longer than `usage_wait`: its known reset is after the end of
        the wait, or, with no known reset, that end came. A run with no restart left is not late.
        """
        end = self.wait_end('usage')
        return now() >= end if reset is None else reset > end

    def review_skip_reason(self, limit, late):
        """Why the run goes on with no external review in place of a wait for this limit, else
        None: only for a `flowrules.review_limit`."""
        if not flowrules.review_limit(self.meta, limit):
            return None
        if late:
            return 'the codex limit lasts past usage_wait'
        if flowrules.rule_skips_review(self.meta, limit):
            return 'codex limit, and the user has rule: skip-review'
        return None

    def skip_limited_review(self, limit, reason):
        """Drop the external review of this run: the limit of its reviewer holds it. A wait of the
        driver that this cancels uses no restart: its restart at the reset does not come."""
        restarts = self.state['restarts']
        if limit.get('handled_by') == 'autopilot' and (limit.get('next_retry_at') or 0) > now() \
                and restarts and restarts[-1]['category'] == 'limit-reset':
            restarts[-1]['category'] = 'limit'
        with self.state_lock:
            self.state.update(skip_external=True, limit=None)
            self.state.setdefault('no_review', reason)
        self.limit_tail = 0
        self.forget_loss('usage')
        log_decision(self.sdir, kind='recovery', by='autopilot',
                     text=f'the run goes on with no external review: {reason}',
                     reason=limit.get('pattern'))

    def sleep_for_limit(self, delay):
        """The sleep of a limit wait of the driver; False as `sleep_interruptible`."""
        self.limit_sleep = True
        try:
            return self.sleep_interruptible(delay)
        finally:
            self.limit_sleep = False

    def cut_short(self, limit):
        """True when a shorter `usage_wait` ends this wait of the driver: the known reset is after
        the new end. With no known reset: the new end came, and the planned check is after it.
        """
        reset, end = self.reset_ahead(limit), self.wait_end('usage')
        if reset is not None:
            return reset > end
        if self.reset_came(limit):
            return False  # the runner tries the reviewer
        # the check at the end of the wait still runs: its delay is rounded up to a full second
        return now() >= end and limit.get('next_retry_at', 0) > end + 1

    def skip_in_wait(self):
        """True when the wait for this limit of the review ends now: the user drops the review
        (`AP skip-review` or `rule: skip-review`), or a shorter `usage_wait` cuts it short. The
        runner starts with no review."""
        limit = self.state.get('limit') or {}
        if not flowrules.review_limit(self.meta, limit):
            return False
        if self.state.get('skip_external'):
            reason = self.state.get('no_review') or 'asked by the user'
        else:
            reason = self.review_skip_reason(limit, self.cut_short(limit))
        if not reason:
            return False
        self.skip_limited_review(limit, reason)
        self.event('review-skipped', how='restart without external review')
        return True

    def wait_out_limit(self, err):
        """The CLI exited on a limit: wait, then start the runner again. True to start it. A limit
        that skips the external review starts it at once.

        reset known, before the end of `usage_wait`   wait until the reset; it uses one try
        reset known, after this end                   no wait: the run failed
        reset not known                               a check each 15 minutes with no try used,
                                                      until this end
        """
        limit = self.state.get('limit') or self.new_limit()
        self.state['limit'] = limit
        end, reset = self.wait_end('usage'), self.reset_ahead(limit)
        reason = self.review_skip_reason(limit, self.late_limit(reset))
        if reason:
            self.skip_limited_review(limit, reason)
            self.event('review-skipped', how='restart without external review')
            return True
        about = f"{err}; resets {limit.get('resets', 'unknown')}"
        if reset is None:
            if now() >= end:
                return self.give_up_limit(limit, err)
            category = 'limit'
            delay = min(int(os.environ.get('AUTOPILOT_LIMIT_WAIT', 900)), end - now())
        else:
            used, most = self.tries_used(), retry.restart_limit(self.meta)
            if reset > end or used >= most:
                return self.give_up_limit(limit, err, reset, None if reset > end else most)
            category, margin = 'limit-reset', reset_margin()
            delay = max(margin, reset + margin - now())
            about += f'; restart {used + 1} of {most}'
        delay = math.ceil(delay)
        limit.pop('reset_open', None)  # the driver waits on this time
        limit.update({'handled_by': 'autopilot', 'next_retry_at': now() + delay})
        limit['retries'] = limit.get('retries', 0) + 1
        self.state['restarts'].append({'t': time.strftime('%H:%M:%S'), 'error': err,
                                       'category': category, 'exit_code': self.state['exit_code']})
        log_decision(self.sdir, kind='recovery', by='autopilot',
                     text=f'waiting {delay} s for a rate limit, then restarting', reason=about)
        self.state['status'] = 'restarting'
        self.state['next_attempt_at'] = now() + delay
        self.event('limit', tool=limit.get('tool'), pattern=err, wait_s=delay,
                   resets=limit.get('resets'), handled_by='autopilot')
        return self.sleep_for_limit(delay)

    def give_up_limit(self, limit, err, reset=None, most=None):
        """The limit takes too long: the run failed, and the agent has it now. False.

        reset: its known reset time; most: the restarts of the session, when all are used.
        """
        limit['handled_by'] = 'agent'
        action = f'AP resume {self.sdir.name}'
        if reset is None:
            return self.end_wait('usage', err, self.no_return('usage', 'reset of the usage limit'),
                                 action)
        clock = time.strftime('%Y-%m-%d %H:%M', time.localtime(reset))
        why = f'and the restart limit is reached ({most})' if most is not None else \
            f"after the end of the wait ({retry.show('usage_wait', self.wait_limit('usage'))})"
        return self.end_wait('usage', err, f'the usage limit resets at {clock}, {why}',
                             f'after {clock}: {action}', resets=limit.get('resets'),
                             resets_in_s=max(0, int(reset - now())))

    def end_waiting_runner(self):
        """Stop a runner that waits in place on a limit when its wait takes too long: at the end
        of `usage_wait`, or at once when the limit resets after this end. A limit that skips the
        external review ends the review only, and the runner goes on.

        The runner has its own retries and knows no end. While a retry runs, its result decides:
        the limit can be over.
        """
        limit = self.state.get('limit') or {}
        if limit.get('handled_by') != 'ralphex' or self.limit_kept \
                or now() >= limit['next_retry_at']:
            return
        late = self.late_limit(self.reset_ahead(limit))
        if self.state.get('phase') == 'external review':
            reason = self.review_skip_reason(limit, late)
            if reason:
                self.skip_limited_review(limit, reason)
                self.break_external_review()
                return
        if late:
            self.limit_over = True  # first: the last lines of the runner do not end the limit
            self.kill_child()

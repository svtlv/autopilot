"""Usage-limit reset times, the wait of a session and the limit view of a session."""

from . import account, retry
from .patterns import RESET_ISO_RE, RESET_TEXT_RE
from .common import now


def parse_reset(line):
    """(epoch or None, display text or None) for a reset time in a limit line."""
    m = RESET_ISO_RE.search(line)
    if m:
        stamp = m.group(1).replace('Z', '+00:00')
        try:
            from datetime import datetime
            return datetime.fromisoformat(stamp).timestamp(), m.group(1)
        except ValueError:
            return None, m.group(1)
    m = RESET_TEXT_RE.search(line)
    return (None, m.group(1).strip()) if m else (None, None)


def session_wait(meta, kind):
    """The seconds of `<kind>_wait` of a session now: the config can change while a wait lasts.
    The supervisor and the watchdog ask here."""
    flow = meta.get('flow')
    return retry.lookup(kind, 'wait', retry.repo_of(flow, meta), flow)[0]


def usage_since(state):
    """The time of the first loss of the wait for a usage limit in a session state, else None. An
    older CLI records no `lost`: there the start of an episode that it waited on counts (its
    episode can stay open while the work goes on)."""
    limit = state.get('limit') or {}
    if 'lost' not in state and 'lost_at' not in state \
            and (limit.get('next_retry_at') or 0) > (state.get('updated') or 0):
        return limit['since']
    return (state.get('lost') or {}).get('usage')


def limit_view(limit):
    """Rate-limit episode with relative times, or None."""
    if not limit:
        return None
    view = {k: limit.get(k) for k in ('tool', 'pattern', 'resets', 'retries', 'handled_by',
                                      'wait_s', 'message')}
    # the episode holds the account record; an old episode has none and reads `unknown`
    view['account'] = account.label(limit.get('account'))
    view['waiting_min'] = round((now() - limit.get('since', now())) / 60)
    if limit.get('next_retry_at'):
        view['next_retry_in_s'] = max(0, int(limit['next_retry_at'] - now()))
    if limit.get('resets_at'):
        view['resets_in_s'] = max(0, int(limit['resets_at'] - now()))
    return view

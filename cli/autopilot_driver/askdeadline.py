"""The end of each question that gets no reply: the last deadline `answer_wait` of `[limits]`.

The timer of the queue (`questions.sweep`) works for the shown head with a recommendation only. So a
question with no recommendation, with `recovery = never` or behind such a head had no end. The conductor
calls `expire` on each pass of an active flow, and each open question then has one:

    asked (`created`) ───────────────── `answer_wait` (24h) ─────────────────► the end
                 └─► shown ── the response time `recovery` (15m) ─► the end (only a question of
                              the key `recovery` with no recommendation)

    the end ─┬─ a recommendation ────► the question takes it, `by auto`
             └─ no recommendation ───► the question is cancelled, and its caller goes on

Note: the first line needs no watcher, no chat and no shown question, and it counts at each position in
the queue. The start is in the record of the question, so a restart of the conductor keeps it.

These questions wait for the owner, with no last deadline (`held`):
- the login question of the supervisor: the pause of the session ends it after `login_wait`
- a question that the owner holds with `question extend --never`
- the question of a stopped run (`run-stopped`): the driver gives it no end, and more time of the
  owner gives it none
- a question whose response time is `never`, such as `draft = never`: the owner set it. The key
  `recovery` is the exception, since the driver asks its own questions with it

More time that the owner gave (`question extend --by`, the reply `wait`) counts from that moment, or
from the time when the question is shown. The question does not end before it, also after `answer_wait`.
`flow resume` starts each time of an open question again: `resumed` of its record.

A question whose answer journal cannot be read is left alone, as in the sweep of the queue.

Nothing ends in a held flow (`flows.HELD_STATES`). `expire` reads the flow state again under the
queue lock, and `flow pause` writes `pausing` while it holds that lock: so a conductor pass that
read `active` before the pause ends nothing.

Layer: it imports `common`, `delivery`, `flows`, `loginwait`, `questions`, `retry` and `watch`. Only
`conductor` imports it.
"""
from . import common, delivery, flows, loginwait, questions, retry
from .watch import queue_lock

RECOVERY = 'recovery'  # the policy key of the questions of the driver


def response_time(q):
    """The seconds that the question gives after it is shown, or None for `never`."""
    return q['extended_s'] if q.get('extended_s') is not None else q.get('timeout')


def held(q):
    """True for a question that has no last deadline (the list above)."""
    if q.get('from') == loginwait.SENDER or q.get('never'):
        return True
    return response_time(q) is None and q.get('decision') != RECOVERY


def ends_at(q, wait_s):
    """The time at which the question q ends with no reply. wait_s: `answer_wait`."""
    since = max(q['created'], q.get('resumed') or 0)
    end, more, seconds = since + wait_s, q.get('extended_s'), response_time(q)
    # the response time starts when the question is shown, or when the owner gave more time
    start = max(since, q.get('shown') or 0, q.get('extended_at') or 0)
    if more is not None:
        end = max(end, start + more)
    if q.get('shown') and not q.get('recommend') and q.get('decision') == RECOVERY \
            and seconds is not None:
        end = min(end, start + seconds)
    return end


def end_one(q):
    """End the open question q (hold the queue lock)."""
    t = common.now()
    waited = round((t - max(q['created'], q.get('resumed') or 0)) / 60, 1)
    if q.get('recommend'):
        questions.settle(q, q['recommend'], 'auto', f'no reply in {round(waited)} min: took the '
                         f"recommended option. {q.get('reason') or ''}", waited=waited)
    else:
        delivery.cancel_one(q, f'no reply in {round(waited)} min, and the question has no '
                            'recommended option', t)


def expire(flow):
    """End each open question of the flow whose time is over. The ids of these questions; a busy
    queue lock gives none, and the next pass tries again."""
    waiting = [q for q in flows.flow_questions(flow) if flows.unanswered(q) and not held(q)]
    if not waiting:
        return []
    wait_s = retry.limit('answer', 'wait', flow)

    def over(q):
        return flows.unanswered(q) and not held(q) and common.now() >= ends_at(q, wait_s)
    if not any(map(over, waiting)):  # no lock for the usual case
        return []
    ended = []
    try:
        with queue_lock(flow, wait=0):
            if (flows.load_flow(flow) or {}).get('state') in flows.HELD_STATES:
                return []
            listed = questions.sweep(flow)
            stuck = delivery.resume_answers(flow, listed, common.now())
            for q in listed:
                if over(q) and q['qid'] not in stuck:
                    end_one(q)
                    ended.append(q['qid'])
    except common.LockTimeout:
        pass
    return ended

"""The starts of one decision in the retry rule (`retry`, step `decision`), and its problem.

One entry of `retry` for each decision: the subject is the story of its record (else `design` or
`flow`), the cause is the decision id, and the id of a try is the session of the start. So a
restart keeps the used tries and the time of the next try, and a new decision (`Try the decision
again`) counts from the start.

    limits of the flow ──► retries(flow), wait(flow)
    new start ──► count ──► the start fails ──► next_start ──► spent | waiting | ready
    decision gave up ──► record (`decision:<subject>:<decision id>`, open)
    a later decision of the same event and subject succeeds ──► solve (solved)
    the record of a past decision is lost for good ──► lost (`decision:<subject>:<old id>`)
    no access to the folder of a past decision ──► no_access (`record:<subject>:<id>`, open)
    the access is back ──► access (solved)

`save_head` is the step `decision-head` of the resume journal (`control.resume_session`):

    a start with a recorded end ─► (commits of the owner) ─► AP resume ─► the tip is its new `head`

Note: `decide.end_head` compares the tip at the next end with this `head`. So only a commit of the
resumed model counts as its fix.

A start that the repair of a 2.2.1 job replaced counts nothing, and it has no delay. A stop (a
stopped session, a quiet flow) is no problem. This module writes through `retry` only; `decide`
calls it under the lock of the decision.
`conductfix` only reads `due` and `problem_id`, and `fixtries` reads `retries`.
"""
from . import (
    common, conductprogress, decidebudget, decidejob, decidelaunch, decidelegacy, decidestore, flows,
    guard, retry)

STEP = 'decision'  # the step of the retry rule, and the class of its problem
READ_STEP = 'record'  # the step of the reads of a record that cannot be read (`decidelost`)
DEFAULT_WAIT = retry.SHIPPED[STEP]['wait']  # of a start that has no time limit in any record
STOPS = ('session-stopped', 'quiet')  # they come from a stop: no problem
HEAD_STEP = 'decision-head'  # the step of the resume journal
# how long a resume waits for the lock of the decision. The recovery of a lost record holds this lock
# and waits for `resume.lock`, which the resume holds: a longer wait would block both
HEAD_LOCK_S = 5


def retries(flow):
    """`decision_retries`: the new starts of one decision after its first."""
    return retry.limit(STEP, 'retries', flow)


def wait(flow):
    """`decision_wait`: the time limit of a start that begins now, in seconds."""
    return retry.limit(STEP, 'wait', flow)


def subject_of(rec):
    """The subject of the entry and of the problem: a story id, `epic`, `design` or `flow`."""
    story = decidebudget.story_of(rec, flows.load_flow(rec['flow']) or {})
    return story or ('design' if rec['event'] in decidejob.DESIGN_EVENTS else 'flow')


def counted_starts(rec):
    """The starts of the decision that count: not the ones that `legacy_repair` replaced."""
    return sum(s.get('problem') != decidelegacy.PROBLEM for s in rec['starts'])


def try_id(begun, number):
    return begun.get('session') or f'start-{number}'  # a start that never launched


def key(rec):
    """(flow, step, subject, cause) of the entry of the decision."""
    return rec['flow'], STEP, subject_of(rec), rec['id']


def problem_id(rec):
    """The id of the problem that `record` writes for the decision."""
    return ':'.join(key(rec)[1:])


def count(rec):
    """Count the newest start, once. With no entry yet (a decision of a version with no entry),
    the earlier counted starts are its used tries."""
    *earlier, begun = rec['starts']
    return retry.start(*key(rec), try_id(begun, len(earlier)), earlier=[
        try_id(s, n) for n, s in enumerate(earlier)
        if s.get('problem') != decidelegacy.PROBLEM])


def reopen(rec):
    """`AP resume` runs the newest start again: the delay counts from its next failure."""
    begun = rec['starts'][-1]
    retry.reopen(*key(rec), try_id(begun, len(rec['starts']) - 1))


def next_start(rec, problem):
    """The newest start failed with problem: `spent` (no new start), `waiting` (a new start
    after `decision_retry_delay`) or `ready`."""
    begun, number = rec['starts'][-1], len(rec['starts']) - 1
    if problem == decidelegacy.PROBLEM:  # the repair: no failed model, and no delay
        retry.forget(*key(rec), try_id(begun, number))
        return 'spent' if counted_starts(rec) > retries(rec['flow']) else 'ready'
    count(rec)  # a kill can come between the saved start and its count
    return retry.failed(*key(rec), try_id(begun, number))['state']


def resumed(begun):
    """True when `AP resume` runs the ended start begun again: a newer session resumes its
    session, or the judged session had no supervisor (`unlaunched`) and a launch of the same id
    goes on now."""
    sid = begun.get('session')
    if not sid:
        return False
    newest = guard.newest(sid)
    if newest != (begun.get('newest') or sid):
        return True
    if not begun.get('unlaunched'):
        return False
    st = common.read_json(common.state_root() / 'sessions' / newest / 'state.json', {}) or {}
    return bool(st.get('pid')) or st.get('status') == 'starting'


def save_head(j, meta, runs):
    """The step `decision-head` of the resume journal j: the branch tip becomes the `head` of a start
    with a recorded end, before its new model starts. runs: the supervisor of the new session
    registered, so the model can have made a commit and the value stays. With no such supervisor, a
    rerun saves the tip again: only the owner can have made a commit since. LockTimeout: the lock of
    the decision is busy, or its record cannot be read now; the journal stays open."""
    again = j.mark(HEAD_STEP) is not None
    saved = j.step(HEAD_STEP, lambda: {} if runs else new_head(meta))
    if again and not runs:
        new_head(meta, always=bool((saved or {}).get('head')))


def new_head(meta, always=False):
    """Save the branch tip as the new `head` of the newest start of the decision of a decide session:
    {'head': tip}, or {} when the start has no recorded end (its commits are of the model) or the
    event needs no commit. always: an earlier try of this resume saved it already."""
    flow, _, did = str(meta.get('decision') or '').rpartition('.')
    if not decidelaunch.is_decide(meta) or not flow:
        return {}
    with decidestore.record_lock(flow, did, wait=HEAD_LOCK_S):
        rec, why = decidestore.read_safe(flow, did)
        if rec is None:
            raise common.LockTimeout(f'the record of decision {did} cannot be read now ({why})')
        begun = rec['starts'][-1] if rec['starts'] else {}
        if not (always or begun.get('end')):
            return {}
        tip = conductprogress.head_now(flow, rec['event'], rec.get('story'))
        if not (begun and tip):
            return {}
        begun['head'] = tip
        decidestore.save(rec)
    return {'head': tip}


def due(rec):
    """True when the decision waits and its delay is over: its next advance starts a model."""
    return rec.get('state') == 'waiting' and bool(rec['starts']) \
        and not resumed(rec['starts'][-1]) \
        and retry.check(*key(rec))['state'] == 'ready'


def record(rec, problem):
    """The open problem of a decision that ends with no usable start; none for a stop, and none for a
    decision that replaced a lost one: `lost` names the lost one."""
    if problem in STOPS or rec.get('recovery') or flows.load_flow(rec['flow']) is None:
        return
    begun = (rec['starts'] or [{}])[-1]
    if begun.get('session'):
        count(rec)
    view = retry.fatal(*key(rec), begun.get('session'))
    flow, cls, subject, cause = key(rec)
    retry.problem(flow, cls, subject, cause, f'the decision model gave no result: {problem}',
                  names=[rec['event']], tries=view['tries'],
                  skipped=f"the event {rec['event']} of decision {rec['ref']}")


def lost(rec, end, why, session=None):
    """The one problem of a past decision whose record is lost, when its recovery ends. rec: its flow,
    id, event, story and subject. end: `decidelaunch.CLOSED` (nothing is missing, so the problem is
    solved at once) or UNRECOVERED (with the action of the owner). session: an old model that does
    not stop: the owner stops it first."""
    flow, cls, subject, cause = key(rec)
    pid, story = f'{cls}:{subject}:{cause}', rec.get('story')
    closed = end == decidelaunch.CLOSED
    if closed and (retry.problems(flow).get(pid) or {}).get('state') == retry.SOLVED:
        return  # a kill came before the end was saved
    steps = (flows.load_flow(flow) or {}).get('steps') or {}
    action = None if closed else f'AP stop {session}' if session else \
        flows.requeue_command(flow, story) if story in steps else f'AP question list --flow {flow}'
    event = rec.get('event') or 'unknown'
    retry.problem(flow, cls, subject, cause, f'the record of the decision is lost: {why}',
                  names=[event], action=action,
                  tries=retry.check(flow, READ_STEP, story or 'flow', cause)['tries'],
                  skipped='' if closed else
                  f"the event {event} of decision {decidestore.ref_of(flow, cause)}")
    if closed:
        retry.solved(flow, pid, why)


def no_access(rec, why):
    """The open problem of a past decision whose folder gives an access error after the last try: no
    recovery can start in it, so only the owner can end the wait."""
    flow, subject, did = rec['flow'], rec['story'] or 'flow', rec['id']
    retry.problem(flow, READ_STEP, subject, did, f'the record of the decision cannot be read: {why}',
                  action=f'restore the access to {decidestore.folder(flow, did)}',
                  tries=retry.check(flow, READ_STEP, subject, did)['tries'],
                  skipped=f"decision {rec['ref']}")


def access(flow, did):
    """`solved` for the open problem of `no_access`: the driver can use the folder again."""
    for pid, note in retry.problems(flow).items():
        if (note.get('class'), note.get('cause'), note.get('state')) == (READ_STEP, did, retry.OPEN):
            retry.solved(flow, pid, 'the driver has access again')


def solve(rec):
    """The decision succeeded: `solved` for each open `decision` problem of an earlier decision
    of the same event and subject."""
    flow = rec['flow']
    retry.succeed(*key(rec))
    for pid, note in retry.problems(flow).items():
        if (note.get('class'), note.get('state')) != (STEP, retry.OPEN):
            continue
        old = decidestore.read_safe(flow, note['cause'])[0] \
            or decidelaunch.pointer(flow, note['cause'])  # its record is lost
        if int(note['cause'][1:]) < int(rec['id'][1:]) \
                and (old.get('event'), old.get('subject')) == (rec['event'], rec['subject']):
            retry.solved(flow, pid, f"decision {rec['ref']}")

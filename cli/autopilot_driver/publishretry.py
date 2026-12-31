"""The common retry rule of a publish (`retry`, step `publish`), for a story, the SIMPLE story and
the epic. One entry for each subject and cause. The push of the base merge of the epic gate has its
own cause (`sync_cause`).

    attempt ──► waiting: no call ──► WAIT
       │
       ▼
    call the publish ──► success ──────────────────────────────────────► DONE
       ├─ a quiet flow (`quiet`), or a lost network: no try counted ───► WAIT
       ├─ a temporary server error, and a try is left ─────────────────► WAIT
       ├─ a closed request of a story (`own_closed`): no try counted ──► CLOSED
       └─ else, or no try left ──► problem `publish:<subject>:<cause>` ► SPENT

Note: after `SPENT`, the caller asks its question. After `CLOSED`, `conductend` blocks the story.

Rules:
- The cause is stable: the run session for a story and for SIMPLE, and the merge commit of the
  last merged story for the epic (`epic_cause`). So a restart of the conductor keeps the count.
- A try repeats only the publish. It starts no plan and no run.
- Each try reads the recorded request first (`prhost.existing_pr`).
- A new publish after a success has all its tries. After the last one, only `Try again` gives new
  tries (`retry.renew`, `renew_on_retry`), and the caller calls it before the question clears.
- A success solves each open publish problem of the subject. A success of the base merge
  (`own_only`) solves only its own one.
- The action of the owner is also right when no question is left to answer: a timer blocked the
  story, or the flow ended. The action of a story names its requeue command (`story_action`). The
  run of a SIMPLE flow gives its own action (`by_hand`): it names the run branch.
- A closed or merged final request (the epic and SIMPLE) gives its own action (`request_step` of
  the result, from `prhost.existing_pr`), also in place of `by_hand`: a publish by hand opens no
  new request.
- The problem of a publish of the epic names its branch and the reason (`epic_words`). Its action is
  also right after the end of the flow.
- The draft state of the final request (`finalpr`) also goes through `attempt`. Its problem has its
  own words (`what`), and its success solves no problem of the publish. It can come after the flow is
  `done` (`quiet`), so its tries count there too: else a refused write would never end.

Layer: it imports `common`, `conductanswer`, `conductasks`, `conductci`, `conductprompt`,
`conductpush`, `conductrec`, `epicstory`, `flows`, `prhost`, `retry` and `simplestory`.
`conductend`, `conductsimple`, `simpleend`, `conductepic`, `conductepicask`, `conductepicend`,
`epicdirty`, `finalpr` and `flowend` import it. It imports none of them.
"""
from typing import NamedTuple, Optional

from . import (
    common, conductanswer, conductci, conductprompt, conductpush, conductrec, epicstory,
    flows, prhost, retry, simplestory)
from .conductasks import TRY_AGAIN, WITH_NO_PROOF

STEP = 'publish'  # the step of the retry rule, and the class of its problem
DONE, WAIT, CLOSED, SPENT = 'done', 'wait', 'closed', 'spent'  # the end of one try
REFUSED = 'refused'  # of `story_stage`: the story asks its question
NOT_ENDED = 'the publish did not end'  # what the problem says
# its action, when no closed or merged request blocks the publish
CORRECT = 'read the flow decision log, correct the cause, then answer `Try again`'

note = conductprompt.note


class Try(NamedTuple):
    kind: str                      # DONE, WAIT, CLOSED or SPENT
    out: Optional[dict] = None     # the result of the publish, when it ran
    problem: Optional[str] = None  # why it did not end


def name_of(subject):
    names = {simplestory.SIMPLE_ID: 'the flow', epicstory.EPIC_ID: 'the epic'}
    return names.get(subject, f'story {subject}')


def attempt(flow, subject, cause, call, offline, skipped, own_closed=False, own_only=False,
            by_hand=None, what=NOT_ENDED, action=CORRECT, quiet=flows.QUIET_STATES):
    """One try of a publish.

    call() runs the publish and gives (its result, None), or (its result or None, the problem).
    offline(problem): True for a lost network. skipped: the work that does not run when no try is
    left. own_closed: the caller writes its own problem for a closed request. own_only: a success
    solves the problem of this cause only. by_hand(): the action of the owner in the problem; None:
    the one of `failure`, with action when no request blocks the publish. The `request_step` of a
    final request comes before both. what: what the problem says happened, as a text or as a
    function of the problem of the call (None: no call ran). what None: the caller writes the
    problem. quiet: the states of the flow in which a failed try counts nothing.
    """
    key = (flow, STEP, subject, cause)
    view = retry.check(*key)
    if view['state'] == 'done':  # `retry.start` keeps the old tries after a success
        view = retry.renew(*key)
    if view['state'] == 'waiting':
        return Try(WAIT)
    if view['state'] == 'spent':
        # a kill can come before the problem note
        failure(flow, subject, cause, view, skipped, None, by_hand, said(what, None), action)
        return Try(SPENT, problem='no try is left: the answer `Try again` gives new tries')
    # a try that a kill stopped (`trying`) keeps its id, so it counts one time
    try_id = f"try-{view['used'] + (view['state'] != 'trying')}"
    retry.start(*key, try_id)
    out, problem = call()
    if problem is None:
        retry.succeed(*key)
        if own_only:
            retry.solved(flow, f'{STEP}:{subject}:{cause}', 'a later sync ended')
        else:
            solve(flow, subject)
        return Try(DONE, out)
    info = flows.load_flow(flow)
    if info is None or info.get('state') in quiet or offline(problem):
        retry.forget(*key, try_id)
        return Try(WAIT)
    if own_closed and (out or {}).get('request_state') == 'closed':
        retry.forget(*key, try_id)
        return Try(CLOSED, out, problem)
    view = retry.failed(*key, try_id) if prhost.temporary(problem) else retry.fatal(*key, try_id)
    if view['state'] != 'spent':
        note(flow, f'a publish of {name_of(subject)} got a temporary error: the conductor tries '
                   'it again', problem)
        return Try(WAIT)
    failure(flow, subject, cause, view, skipped, out, by_hand, said(what, problem), action)
    return Try(SPENT, out, problem)


def said(what, problem):
    return what(problem) if callable(what) else what


def failure(flow, subject, cause, view, skipped, out=None, by_hand=None, what=NOT_ENDED,
            action=CORRECT):
    """The problem of a publish with no try left. A note that is open with the same tries stays. what
    None: no problem."""
    if what is None:
        return
    state, url = (out or {}).get('request_state'), (out or {}).get('request_url')
    if state == 'closed':
        what, action = WITH_NO_PROOF['closed'][:2]
    elif state == 'merged':
        what = 'the pull request was merged without the published commit'
        action = 'run the publish command by hand'
    # the final request (`request_step`): the owner acts on the host, not with a publish by hand
    action = (out or {}).get('request_step') or (by_hand() if by_hand else action)
    retry.problem(flow, STEP, subject, cause, what, tries=view['tries'], skipped=skipped,
                  action=': '.join(filter(None, (action, url))))


def solve(flow, subject, step=STEP, by='a later publish ended'):
    """Solve each open problem of the step and the subject: by says why."""
    for pid, found in retry.problems(flow).items():
        if (found['class'], found['subject'], found['state']) == (step, subject, retry.OPEN):
            retry.solved(flow, pid, by)


def renew_on_retry(flow, asked, subject, cause):
    """New tries when the answer to the open publish question is `Try again` (also a free reply).
    Call it before the question clears."""
    q = conductprompt.find_question(flow, asked.get('qid'))
    if q is None or flows.unanswered(q):
        return
    answer = conductprompt.chosen(q)
    if answer == TRY_AGAIN or conductanswer.free_text(q, answer):
        retry.renew(flow, STEP, subject, cause)


def epic_cause(info):
    """The cause of the final publish: the merge commit of the last merged story."""
    merged = [s for s in (info.get('steps') or {}).values() if s.get('merged_sha')]
    return max(merged, key=lambda s: s.get('merged_at') or 0)['merged_sha'] if merged else 'none'


def sync_cause(info):
    """The cause of the base merge of the epic gate (`epicsync`): its own entry and problem, so a
    success of the merge says nothing about the publish of the request."""
    return f'sync-{epic_cause(info)}'


def proof_cause(head):
    """The cause of the last proof read of the final request before the end, for the head `head`."""
    return f'proof-{head}'


def epic_words(info, what='the publish of {} did not end'):
    """The words of the problem of a publish of the epic, for `attempt`: what happened to its branch, and
    the reason."""
    text = what.format((info.get('epic') or {}).get('branch'))
    return {'action': 'correct the cause, then answer `Try again`. After the end of the flow: '
                      f"AP design publish --flow {info['flow']}",
            'what': lambda problem: f'{text}: {problem}' if problem else text}


# the publish of a story ------------------------------------------------------------------------

def story_action(flow, sid):
    """The action of the owner for a story that cannot publish. The question of the story can be
    closed when the owner reads the report, so the action also names the requeue command."""
    return f'{CORRECT}. With no open question, run `{flows.requeue_command(flow, sid)}`'


def story_stage(flow, sid, step, story):
    """The stage `ran` of a story: publish the run once, then wait for its checks. Only a remote
    with no host has no checks to wait for.

    (REFUSED, problem): the story asks its question. (CLOSED, None): the request was closed, so
    the story gets no proof (its URL is in the step field `pr`). (None, None): the stage moved on,
    or it waits.
    """
    session = story['run_session']
    if conductpush.published(flow, sid, step, session) and not conductpush.unpublished(step):
        problem = conductpush.fast_forward(flow, sid, step)
        if problem:
            return REFUSED, problem
    if not conductpush.published(flow, sid, step, session) or conductpush.unpublished(step):
        def call():
            out, problem = conductpush.publish_story(flow, sid, session, step.get('worktree'))
            if not problem and not conductpush.published(flow, sid, step_of(flow, sid), session):
                problem = common.one_line(out.get('skipped')) or 'the publish recorded no request'
            return out, problem

        got = attempt(flow, sid, session, call,
                      lambda problem: conductpush.offline(flow, 'publish', problem, sid),
                      f'the merge of story {sid}', own_closed=True, action=story_action(flow, sid))
        if got.kind == WAIT:
            return None, None
        if got.kind == SPENT:
            return REFUSED, got.problem
        if got.kind == CLOSED:
            flows.record_step(flow, sid, pr=got.out.get('request_url'))
            return CLOSED, None
        step = step_of(flow, sid)
        note(flow, f'the conductor published story {sid}', step.get('pr') or got.out.get('skipped'))
    solve(flow, sid)  # also after a publish by hand
    pr, sha = step.get('pr'), step.get('published_sha')
    progress = conductrec.stage_progress(story, publish={'sha': sha, 'pr': pr})
    if conductpush.no_host(flow):  # ci=None: no old request for the merge to compare
        conductrec.update_story(flow, sid, stage='merge', ci=None, progress=progress)
        note(flow, f'story {sid} goes on with no CI wait', 'its remote has no host')
    else:  # also with no request: nobody can read its checks, so the wait ends with no proof
        conductrec.update_story(flow, sid, stage='ci', progress=progress,
                                ci=conductci.new(pr, sha))
        note(flow, f'the conductor waits for the checks of story {sid}',
             pr or 'the story has no pull request')
    return None, None


def step_of(flow, sid):
    """The story of flow.json now."""
    return ((flows.load_flow(flow) or {}).get('steps') or {}).get(sid) or {}

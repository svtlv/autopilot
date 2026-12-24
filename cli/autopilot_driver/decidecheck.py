"""The checks of a decision outcome against the real state (Story 10).

A decision model writes an outcome in `result.json`. The driver keeps it only when the real state
shows it: `check(rec, result)` gives `(ok, reason class)`. Each check reads the state and changes
nothing. An outcome that the event does not allow is not ok (`outcome`).

    event                                       answered            fixed
    design-prompt, plan-prompt, review-choice   prompt_closed       -
    design-format                               -                   design_ready
    run-failed                                  -                   newer_run
    ci-failed                                   -                   checks_pass
    merge-conflict                              -                   merged
    plan-change                                 -                   plan_changed

A decision whose record is lost has no outcome. `over(rec)` says from the real state whether its work
is done already, and `at_start(rec)` gives the facts of its start that `over` compares.

`asked` is allowed for every event (`question_open`): the question belongs to the flow, it is
open, it has a recommendation and it is newer than the start of the model.

A relative subject `file` is a path in the folder of the event (`rec['folder']`). `plan-change`
compares the plan with `rec['file_sha']`, which `decide` writes at the first start (`file_sha`).
For the virtual story of a SIMPLE flow (`simplestory`), that folder is the flow repository before
the run, and `newer_run` looks at the runs with no `step`.

For the virtual story `epic` (`epicstory`: the final pull request of an epic), `ci-failed` reads the
checks of the request of the epic and of the head of `epic/<slug>` (strict: a `none` needs a clean
merge state, and a host that shows another head gives no result), and `merge-conflict` reads the
epic worktree (`epicstory.fixed`: no open merge, the base in the branch, the branch pushed).
"""
import hashlib
from pathlib import Path

from . import (
    ciwait, common, decidejob, design, epicstory, flowdone, flows, guard, plancheck, retry,
    sessions, simplestory)

PLAN_PASSES = ('ready', 'warnings')  # the verdicts of plancheck.check_plan that a runner takes
# the reason classes of a state that can still change: check again, up to CHECK_WAIT_S. After that
# time no check failed yet, so `decide` asks no driver question: the caller goes on with its CI wait
NOT_FINAL = ('pending', 'lookup')
# the reason classes of a `fixed` that the real state refutes: `decide` asks no driver question,
# because the caller starts the next attempt or asks its own question (`conductfix`)
REFUTED = ('checks', 'no-merge', 'new-pr')
# the results of the checks of a fix that only the user can change: no check failed, so no attempt
# follows, and the caller asks its own question
NEEDS_USER = ('manual', 'closed')
NO_QUESTION = REFUTED + NEEDS_USER + NOT_FINAL


def subject_path(rec):
    """The path of the subject file: a relative one is in the folder of the event."""
    path = Path(rec['subject']['file'])
    return path if path.is_absolute() else Path(rec.get('folder') or '.') / path


def file_sha(rec):
    """The sha256 of the subject file, or None when the event has no file or it is gone."""
    if not (rec.get('subject') or {}).get('file'):
        return None
    try:
        return hashlib.sha256(subject_path(rec).read_bytes()).hexdigest()
    except OSError:
        return None


def session_files(sid):
    """(session.json, state.json) of a session id; ({}, {}) for a bad id or a gone session. A
    missing session.json asks the state mirror first: a lost state folder is no unknown session."""
    if not isinstance(sid, str) or not common.FLOW_ID_RE.fullmatch(sid):
        return {}, {}
    sdir = common.state_root() / 'sessions' / sid
    if not (sdir / 'session.json').exists():
        common.on_missing(sdir)  # a lost state folder: the mirror brings it back
    meta = common.read_json(sdir / 'session.json', {})
    st = common.read_json(sdir / 'state.json', {})
    return (meta if isinstance(meta, dict) else {}), (st if isinstance(st, dict) else {})


def started(rec):
    """The time of the newest start: the model ran after it."""
    return ((rec.get('starts') or [{}])[-1]).get('time') or 0


def question_open(rec, result):
    """`asked`: the question of qid is in the queue of the flow, open, with a recommendation,
    and the model added it after its start."""
    qid = result.get('qid')
    q = next((q for q in flows.flow_questions(rec['flow']) if q.get('qid') == qid), None)
    if q is None or q.get('flow') != rec['flow']:
        return False, 'question'
    subject = rec['subject']
    draft = decidejob.draft_review(rec['event'], subject)
    if draft and (q.get('kind'), q.get('question'), q.get('decision'), q.get('session'),
                  str(q.get('prompt_id'))) != ('draft', *draft, subject['session'], subject['prompt']):
        return False, 'question'
    if not flows.unanswered(q) and not (draft and q['state'] == 'answered'):
        return False, 'question-closed'
    if not q.get('recommend'):
        return False, 'no-recommendation'
    created = q.get('created')
    if not isinstance(created, (int, float)) or created < started(rec):
        return False, 'question-old'
    return True, None


def prompt_closed(rec, _result):
    """`answered`: the subject session (and the session that resumes it) no longer waits on the
    prompt, and it did not fail."""
    subject = rec['subject']
    meta, _ = session_files(subject['session'])
    if meta.get('flow') != rec['flow']:
        return False, 'session'
    for sid in sorted({subject['session'], guard.newest(subject['session'])}):
        st = sessions.read_state(common.state_root() / 'sessions' / sid)
        # `check` gives `unreadable`, `over` gives OPEN: the prompt can still wait
        if st is None or sessions.prompt_unknown(st):
            raise ValueError(f'the state of the session {sid} cannot be read')
        if st.get('status') == 'failed':
            return False, 'session-failed'
        if str((st.get('waiting') or {}).get('id')) == str(subject['prompt']):
            return False, 'prompt-open'
    return True, None


def design_ready(rec, _result):
    """`fixed` of `design-format`: `design check` calls the epic ready."""
    ready = design.check_design(subject_path(rec))['verdict'] == 'ready'
    return (True, None) if ready else (False, 'design')


def newer_run(rec, _result):
    """`fixed` of `run-failed`: a run session of the story that started after the failed one is
    alive (its supervisor runs) or done."""
    subject = rec['subject']
    old_meta, _ = session_files(subject['session'])
    if old_meta.get('flow') != rec['flow']:  # an unknown session: no age to compare with
        return False, 'session'
    oldest = guard.age_key(subject['session'], old_meta)
    for sid, meta in guard.session_metas().items():
        if meta.get('flow') != rec['flow'] or meta.get('kind') != 'run' \
                or not simplestory.of_story(meta, subject['story']) \
                or guard.age_key(sid, meta) <= oldest:
            continue
        _, st = session_files(sid)
        alive = st.get('pid') and st.get('status') not in sessions.ENDED \
            and not sessions.session_lost(st)
        if alive or st.get('status') == 'done':
            return True, None
    return False, 'no-run'


def step_of(rec):
    """The step of the story of a `ci-failed` record in flow.json now ({} for an unknown one); for
    the story `epic` the epic in the form of a step (`epicstory.step_of`)."""
    story, info = str((rec.get('subject') or {}).get('story')), flows.load_flow(rec['flow']) or {}
    if epicstory.is_epic(story):
        return epicstory.step_of(info)
    return (info.get('steps') or {}).get(story) or {}


def published(rec):
    """(commit, request) of the story of a `ci-failed` record now, from one read of flow.json: a
    publish writes each field in its own step, so two reads could see two different states. Each
    value is None when it is empty."""
    step = step_of(rec)
    return step.get('published_sha') or None, step.get('pr') or None


def checks_pass(rec, _result):
    """`fixed` of `ci-failed`: a lookup of the request now finds checks that let it merge.

    The rules of the CI wait (`ciwait.advance`) apply: checks that run, or no checks within
    `no_checks_wait` of the end of the model (the host has not started the checks of the
    fix yet), are not final (`pending`). Checks that fail within `ciwait.POLL_S` of the end can
    be the old checks of the head before the push: not final either. A failed lookup (the
    network, a time limit) is not final (`lookup`). A result that is no pass and no failure is its
    own reason class (NEEDS_USER).

    The commit and the request come from one read before the lookup (`published`). The commit goes
    into rec (`sha`, `checked_pr`): the caller merges only them, so a publish during the lookup
    never counts as checked. A story with no request is in a publish (it drops the request first):
    not final."""
    rec['sha'], pr = published(rec)
    rec['checked_pr'] = pr
    if pr is None:
        return False, 'pending'  # the publish has not recorded its request: no checks to read
    if pr != rec['subject']['pr']:
        return False, 'new-pr'  # a publish replaced the request: these checks are of another one
    found = ciwait.look_up(rec['subject']['pr'], rec.get('folder'))
    if found is None:
        return False, 'lookup'
    epic = epicstory.is_epic(rec['subject'].get('story'))
    if epic and rec['sha'] and found.get('head') and found['head'] != rec['sha']:
        return False, 'pending'  # the host shows an older head: these checks are not of the fix
    now = common.now()
    end = (rec.get('starts') or [{}])[-1].get('end') or now
    # a story with a merge conflict reads its checks strict: the host runs no checks for a request
    # that has a conflict, so a `none` needs a merge state that is not `unknown` (`ciwait.advance`)
    result = ciwait.advance({'t': end}, found, now, retry.ci_limits(rec['flow']),
                            strict=epic or flowdone.conflicted(step_of(rec)))
    result = result.get('result')
    if result in ciwait.MERGEABLE:
        return True, None
    # `unknown`: this one lookup has no answer (host_retries 0), so it says nothing of the fix
    if result in (None, 'unknown') or now - end < ciwait.POLL_S:
        return False, 'pending'
    return False, result if result in NEEDS_USER else 'checks'


def merged(rec, _result):
    """`fixed` of `merge-conflict`: the story record shows a merge with no conflicts. The epic has
    no merge to record: its worktree shows the fix (`epicstory.fixed`)."""
    if epicstory.is_epic(rec['subject']['story']):
        return epicstory.fixed(flows.load_flow(rec['flow']) or {})
    step = ((flows.load_flow(rec['flow']) or {}).get('steps') or {}).get(
        str(rec['subject']['story'])) or {}
    ok = bool(step.get('merged_sha')) and not step.get('conflicts')
    return (True, None) if ok else (False, 'no-merge')


def plan_changed(rec, _result):
    """`fixed` of `plan-change`: the plan differs from its bytes at the first start, and the
    runner can use it."""
    now = file_sha(rec)
    if now is None or now == rec.get('file_sha'):
        return False, 'unchanged'
    verdict = plancheck.check_plan(subject_path(rec))['verdict']
    return (True, None) if verdict in PLAN_PASSES else (False, 'plan')


PROMPT_EVENTS = ('design-prompt', 'plan-prompt', 'review-choice')
FIX_EVENTS = ('ci-failed', 'merge-conflict')
DONE, OPEN, GONE, LOOKUP = 'done', 'open', 'gone', 'lookup'  # the answers of `over`
CHECKS = {
    **{(event, 'answered'): prompt_closed for event in PROMPT_EVENTS},
    ('design-format', 'fixed'): design_ready,
    ('run-failed', 'fixed'): newer_run,
    ('ci-failed', 'fixed'): checks_pass,
    ('merge-conflict', 'fixed'): merged,
    ('plan-change', 'fixed'): plan_changed,
    **{(event, 'asked'): question_open for event in decidejob.EVENTS},
}


def check(rec, result):
    """(ok, reason class) of the outcome of result for the event of the record. A pair that the
    event table does not allow is not ok; a state that cannot be read is not ok either. A check of
    `ci-failed` `fixed` puts the published commit into rec (`sha`): the caller merges only it."""
    outcome = result['outcome']
    found = CHECKS.get((rec['event'], outcome))
    if found is None:  # the keys of CHECKS are the allowed pairs of decidejob.EVENTS
        return False, 'outcome'
    try:
        return found(rec, result)
    except (OSError, ValueError):
        return False, 'unreadable'


def at_start(rec):
    """The facts of the real state before the model starts, for `job.md`: the published commit of a
    fix (for the checks of the epic: the pushed head of its branch), or the sha256 of the plan. {}
    for each other event, and for a fact that nobody knows."""
    if rec['event'] == 'plan-change':
        found = {'plan': file_sha(rec)}
    elif rec['event'] in FIX_EVENTS:
        epic = rec['event'] == 'ci-failed' and epicstory.is_epic(rec['subject'].get('story'))
        found = {'published': epicstory.pushed_head(flows.load_flow(rec['flow'])) if epic
                 else published(rec)[0]}
    else:
        return {}
    return {key: value for key, value in found.items() if value}


def fix_pushed(rec):
    """(ok, reason class) of a lost decision of FIX_EVENTS: its story is merged (the conflict of the
    epic is solved: `epicstory.fixed`), or another commit is published than at its start."""
    before, epic = (rec.get('at_start') or {}).get('published'), \
        epicstory.is_epic(rec['subject']['story'])
    if not epic or rec['event'] == 'merge-conflict':
        ok, why = merged(rec, None)
        if ok or epic:
            return ok, why
    now = epicstory.pushed_head(flows.load_flow(rec['flow'])) if epic else published(rec)[0]
    if now is None:
        return False, 'lookup' if epic else 'no-merge'
    return (True, None) if before and now and now != before else (False, 'no-merge')


def over(rec):
    """What the real state says of a decision whose record is lost: DONE (its work is done, or its
    prompt is closed), GONE (its session or its file is gone: no new decision can do it), LOOKUP (the
    remote gave no answer) or OPEN. rec: its flow, event, subject, `at_start`, `file_sha`, folder and
    `finished` (`decidelost.finished`: a model that did not finish can leave half of a plan edit)."""
    event = rec['event']
    try:
        if event in PROMPT_EVENTS:
            ok, why = prompt_closed(rec, None)
            ok = ok or why == 'session-failed'  # nobody waits on its prompt
        elif event == 'run-failed':
            ok, why = newer_run(rec, None)
        elif event in FIX_EVENTS:
            ok, why = fix_pushed(rec)
        elif not subject_path(rec).is_file():
            return GONE
        elif event == 'design-format':
            ok, why = design_ready(rec, None)
        else:  # with no hash of its start, nothing shows a change of the plan
            ok, why = plan_changed(rec, None) if rec.get('file_sha') and rec.get('finished') \
                else (False, 'unchanged')
    except (OSError, ValueError):
        return OPEN
    return DONE if ok else {'session': GONE, 'lookup': LOOKUP}.get(why, OPEN)

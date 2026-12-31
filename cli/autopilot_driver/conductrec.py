"""The conductor record of a flow (Story 4): `<flow folder>/conductor.json`.

The conductor (`AP flow conduct`) runs a complex or a simple flow with no worker and no chat. The
record keeps each step that it did, so a conductor that starts again continues at the same step and
asks no answered prompt again:

    pid, token      the conductor process and its start token (a pid used again is not it)
    state           running | waiting | done | stopped (done and stopped: nothing restarts it)
    stage, step     where the conductor is (`design`, `design-review`) and its last step
    design_session  the design session of the flow that the conductor reads
    superseded      the design sessions that `Start the design again` replaced
    handled         prompt key: the decision ref or the question id of that prompt
    check           the `design check` verdict with the blob of the epic
    review_qid      the design-review question
    ask             the open driver question of the conductor: {qid, why, session}
    stories         story id: the story record of the story stages (Story 11, `story`); a simple
                    flow has the one id `simplestory.SIMPLE_ID` (Story 15):
                        stage         worktree | plan | run | ran | ci | merge | ended; of a
                                      simple flow: plan | explain | decide | run | publish
                        plan_session  the plan session of the story (`guard.newest` follows it)
                        plan_file     the plan file of the done plan session
                        run_session   the run session of the story (`guard.newest` follows it)
                        resume        true in the stage `worktree` of a story that is queued again
                                      and goes on with its done run: no plan and no run starts
                        superseded    the plan sessions that `Plan again` replaced; of a
                                      simple flow also the path of its given plan file
                        ask           the open driver question of the story: {qid, why, session}
                        limit_rule    the run that the rule `skip-review` started again, in
                                      an older CLI
                        rebuilt       true for a story that `flow rebuild` found started, until
                                      it starts again or gets `Plan again`: its branch is read
                                      before a plan session starts (`conductstart.continues`)
                        review_only   true when the conductor added `--review` to a run of
                                      this rebuilt story (`sessions.tasks_again`)
                        decision      the ref of the open decision of the story
                        failed        failed run session id: {refs: its `run-failed`
                                      decisions, answered: the follow-up of the answer started,
                                      answer: [question, answer] of that follow-up, retried: the
                                      `Try the decision again` starts, grant: `Try again` of the
                                      driver question allows one more start} (`conductfail`)
                        ci            the CI wait of the story (Story 12): {url, sha: the published
                                      commit, t: a failure that was read before this time does not
                                      count}. The start of `ci_wait` and the result are in `commits`
                        fix           event (`ci-failed`, `merge-conflict`): its decision cycle,
                                      {refs: its decisions, answered, answer, base: the attempts
                                      of the cycles before, exhausted: the limit is reached,
                                      taken: the decision whose commit goes through the stages,
                                      grant: the accepted retry that has no decision yet,
                                      {question, by} (`fixtries`)}
                        allowance     event: the question whose timer answer used the one extra
                                      fix attempt of the event. Only a requeue clears it
                        progress      the commits that the driver verified at each end stage
                                      (`conductprogress`): {conflict: {story, epic: the two
                                      commits}, publish: {sha, pr}, merge: {sha, epic}}. A new
                                      cycle keeps it. The checks of a commit are in `commits`
                    these fields are of a simple flow only:
                        title, goal   of the plan, for the pull request when its file is gone
                        places        the places that the implement question offers, in the order
                                      of its options: {option, run_args, path, text}
                        place         the one that the user, the timer or `decide = 0` chose
                        explain       the path of the newest plan explanation
                        question      the id of the newest implement question
                        revisions     the rounds of the implement question that ended: one for
                                      each `Revise the plan`
                        revise        the open round of `Revise the plan` (`simpledecide`): {text:
                                      what must change, ask: the question for it, ref: its
                                      `plan-change` decision, after: the decision before it,
                                      answer: [question, answer] that the decision applies}
                        published     what the publish of the run gave, {pr, pushed, skipped}:
                                      no second publish runs
                    the virtual story `epic` (Story 14, `epicstory`: the final pull request) has a story
                    record too, for its `fix` cycles of the events `ci-failed` and `merge-conflict`
                    and its field `ci`. It is never in `flow.json`, and its stage is `ended`: it
                    has no stage of a story, so `claim_stage` and `watched` see no work in it
    trail           story id: each stage that the story had, in order (`add_trail`). `edit` adds a
                    changed stage in the same write, so the message bus misses no short one
                    (`busfacts`). It is never cut. The virtual story `epic` has none
    epic            the end of the epic (Story 12): {pr: its pull request, ask: the open driver
                    question of the epic step, {qid, why}, synced: {head, t} of the last sync of the
                    base, base_since: the head where the count of the base merges starts
                    (`epicsync.base_merges`), last_merge: {end: the count `ends` of flow.json, due,
                    head} of the one more base merge that the last look of this end gets at the limit
                    (`conductepicend`; due: `base` did not make it yet; head: the epic head before
                    it, only while it is due), dirty: the files that
                    hold the gate (`epicdirty`), refused: the question of the last publish with no
                    try left, tried: the start of that publish}
    changes         story id: how far the conductor is with the change requests of the story
                    (Story 13, `change`; the changes are in `changes.jsonl`):
                        wanted        the change ids that the story has to get. A change for the
                                      flow is here for each story that was not merged
                        batch         the change ids that the conductor applies now
                        phase         the step of the batch (CHANGE_PHASES); null: no batch, and
                                      the stages of the story go on (`changeapply.owns`)
                        session       the run session that the batch stopped
                        done          the change ids of the batch that are in the plan
                        refs          change id: the ref of its newest `plan-change` decision
                        last          the ref of the newest one of the story, also after the
                                      batch of its change ended
                        answered      change id: [question, answer] of the user that its newest
                                      decision applies (`changerun`)
    commits         commit: its CI record (`cicommit`). It is not in the story record, so a new
                    story record never starts the wait of a commit again:
                        url           the request whose checks were read
                        t             the start of `ci_wait`
                        strict        the request had a conflict (`ciwait.judge`)
                        polled, offline   the last read, and if it found no network
                        next          the time of the next read after a failed one, else null
                        errors        the failed reads in a row
                        result, cause, passed, failures, skipped, unavailable, unfinished,
                        permitted, failed, total, merge  the last result (`ciwait.Outcome`), null
                                      while the wait goes on
                        review        the host said that an approval is missing
                        jobs          the runner tries and the history of each job (`cicommit.JOB`)
    taken           subject: the questions whose recommended option a timer took (`answered`). The
                    subject is a story id, `simple`, `epic` or `design` (the design stage). A
                    question is the `why` of a driver question, or `decision_key`. The driver asks
                    such a question no second time (`conductgiveup`). An answer of the owner clears
                    the marks of its subject, and a requeue the marks of its story and of `epic`
    given_up        the part that ends the flow, since nobody can go on with it (`conductgiveup`):
                    {subject, reason, cause, action}. Each pass does the rest of that end. The end
                    pass (`endpass`) writes it with the cause `conductor`, and for a SIMPLE flow with
                    `run`: the run that it publishes, or null
    stop_reason     why the stop path ran (state `stopped`)
    halt_point      where the flow was before a stop or a pause, for `flow resume` (`save_point`):
                    {stage, step, state, stories: story id: its stage}
    restarts        the watchdog starts with no progress in the record (`count_restart`)
    restart_mark    the step fields at the last watchdog start (`progress_mark`)
    refused         why the watchdog starts the conductor no more: the end pass ends the flow
                    (`endpass`). A start by the owner and a requeue clear it. It stays in the record
                    of a flow that the end pass ended
    updated         the time of the last write

The record is in the state mirror (`mirror.MIRRORED`). Each change reads it again under its own
lock and writes it with `write_json`. `edit` is the one path of a change, except `flowreopen`: it
holds the lock itself, so it also calls `add_trail` itself.

`flow resume` makes old answers count no more (`superseded` of flow.json, the rule `obsolete`). Each
reader of an old answer skips these questions. It changes no question, no answer and no log.

The watchdog (`conductwatch`) starts a lost conductor again: `pending` (work is left) and
`restart_due` (work is left and no conductor lives). `simplestory.has_work` is the rule for the
kind and the state of the flow. The watchdog counts each start with `count_restart`:
`conductor_retries` starts in a row that change no step field end the restarts (`refused`), with
the problem `conductor:flow:<hash of restart_mark>`. It is `solved` when a conductor ends the flow
(`solve_restarts`), and it stays open when the end pass does it.

`owns` tells the readers of the claims (`flow recover`) that the claim `driver`
is no chat worker: the conductor runs the parts of the flow, and the watchdog starts a lost one.
`flow recover` also gives one `continue` item that starts a lost conductor (`restart_due`).

Layer: it imports only `common`, `epicstory`, `flows`, `retry` and `simplestory`. The caller gives
the test of a finished flow (`flowdone.flow_finished`) to `pending`, `restart_due` and `owns`, so
this module stays below `flowdone`.
"""
import contextlib
import hashlib
import json

from . import common, epicstory, flows, retry, simplestory
from .common import now, read_json, write_json

RECORD = simplestory.RECORD
LOCK = 'conductor-record.lock'  # the lock of a record change
PROCESS_LOCK = 'conductor.lock'  # held while a conductor process runs
LABEL = 'driver'  # the claim and lease label of the conductor
RESTARTS = 'conductor'  # the class of the problem of a conductor that nothing restarts
STORY = 'story'  # the class of the problem of a story that ended with no merge
STATES = ('running', 'waiting', 'done', 'stopped')
FINAL = ('done', 'stopped')  # a record that no restart continues
DEFAULTS = {'pid': None, 'token': None, 'state': 'running', 'stage': None, 'step': None,
            'design_session': None, 'superseded': [], 'handled': {}, 'check': None,
            'review_qid': None, 'ask': None, 'stories': {}, 'trail': {}, 'epic': None,
            'changes': {}, 'commits': {}, 'taken': {}, 'given_up': None,
            'stop_reason': None, 'halt_point': None, 'restarts': 0, 'restart_mark': None,
            'refused': None, 'updated': None}
# the step fields: a start of the conductor that changes none of them made no progress
PROGRESS = ('state', 'stage', 'step', 'design_session', 'superseded', 'handled', 'check',
            'review_qid', 'ask', 'stories', 'epic', 'changes', 'commits', 'taken',
            'given_up')
DESIGN = 'design'  # the subject of the design stage in `taken` and `given_up`: it has no story
STOPS = ('stop the story', 'stop the flow', 'stop here', 'stop')  # the replies that stop the flow
MODEL_STOPS = STOPS[:2]  # the answers to a model question that stop the flow
REJECT = 'reject'  # the action of a draft that the user rejects
KEEP_PAUSED = 'Keep the flow paused'  # the answer that pauses the flow (a stopped run)
YES = 'yes'  # the only answer of a design review that approves the epic
# `explain`, `decide` and `publish` are stages of a SIMPLE flow only
STORY_STAGES = ('worktree', 'plan', 'explain', 'decide', 'run', 'ran', 'publish', 'ci', 'merge',
                'ended')
STORY_DEFAULTS = {'stage': 'worktree', 'plan_session': None, 'plan_file': None,
                  'run_session': None, 'resume': False, 'superseded': [], 'ask': None,
                  'limit_rule': None, 'review_only': False, 'rebuilt': False,
                  'decision': None, 'failed': {}, 'ci': None, 'fix': {}, 'allowance': {},
                  'progress': {'conflict': None, 'publish': None, 'merge': None},
                  # of a SIMPLE flow only
                  'title': None, 'goal': None, 'places': [], 'place': None, 'explain': None,
                  'question': None, 'revisions': 0, 'revise': None, 'published': None}
CHANGE_PHASES = ('stopping', 'revising', 'committed', 'resuming')
CHANGE_DEFAULTS = {'wanted': [], 'batch': [], 'phase': None, 'session': None, 'done': [],
                   'refs': {}, 'last': None, 'answered': {}}
COMMIT_DEFAULTS = {'url': None, 't': None, 'strict': False, 'polled': None, 'offline': False,
                   'errors': 0, 'next': None, 'result': None, 'cause': '', 'passed': [],
                   'failures': [], 'skipped': [], 'unavailable': [], 'unfinished': [],
                   'permitted': [], 'failed': 0, 'total': 0, 'merge': 'unknown', 'review': False,
                   'jobs': {}, 'lost': None}


def path(flow):
    return common.flow_dir(flow) / RECORD


def _filled(data, defaults=DEFAULTS):
    """data with each missing field at its default (a new list or map for each record)."""
    rec = {key: (list(value) if isinstance(value, list) else dict(value)
                 if isinstance(value, dict) else value) for key, value in defaults.items()}
    rec.update(data)
    return rec


def _folder(flow):
    """The folder of a known flow; a lost state folder comes back from the mirror first."""
    folder = common.flow_dir(flow)
    if not (folder / 'flow.json').is_file():
        common.on_missing(folder)
    return folder


def read(flow):
    """The record of the flow with each field, or None when the flow has no conductor record."""
    data = read_json(_folder(flow) / RECORD)
    return _filled(data) if isinstance(data, dict) else None


def _stages(rec):
    """{story id: its stage} of the stories in rec, with no `epic`: it has no stage of a story."""
    return {sid: story['stage'] for sid, story in (rec.get('stories') or {}).items()
            if isinstance(story, dict) and story.get('stage') and not epicstory.is_epic(sid)}


def add_trail(rec, sid, stage):
    """In rec: the story sid has the stage now. The same stage two times in a row is no change."""
    trail = dict(rec.get('trail') or {})
    trail[sid] = [*trail.get(sid, ()), stage]
    rec['trail'] = trail


@contextlib.contextmanager
def edit(flow):
    """The record (a new one when it has none) for a change under its lock. It is written with
    `write_json` when the block ends with no error, with each changed stage in the `trail`.
    FlowError: the flow is unknown."""
    folder = _folder(flow)
    if not (folder / 'flow.json').is_file():  # no lock file in the folder of an unknown flow
        raise flows.FlowError(f'unknown flow {flow}: it has no flow.json')
    with common.file_lock(folder / LOCK):
        data = read_json(folder / RECORD)
        rec = _filled(data if isinstance(data, dict) else {})
        before = _stages(rec)
        yield rec
        for sid, stage in _stages(rec).items():
            if stage != before.get(sid):
                add_trail(rec, sid, stage)
        if rec.get('state') not in STATES:
            raise ValueError(f"bad conductor state {rec.get('state')!r}: use {', '.join(STATES)}")
        rec['updated'] = now()
        write_json(folder / RECORD, rec)


def update(flow, **fields):
    """Set fields in the record of the flow; returns a copy of the record."""
    with edit(flow) as rec:
        rec.update(fields)
    return dict(rec)


def save_point(flow):
    """Save the continuation point `halt_point` before a stop or a pause: the step of the record
    and the stage of each story. A record whose step is `stop` already keeps the point that it has,
    and a flow with no record gets none."""
    if (read(flow) or {}).get('step', 'stop') == 'stop':
        return
    with edit(flow) as rec:
        if rec.get('step') != 'stop':  # again under the lock
            rec['halt_point'] = {
                'stage': rec.get('stage'), 'step': rec.get('step'), 'state': rec.get('state'),
                'stories': {sid: story(rec, sid)['stage'] for sid in rec.get('stories') or {}}}


def story(rec, sid):
    """The story record of the story sid in the record rec, with each field (a new copy)."""
    data = ((rec or {}).get('stories') or {}).get(sid)
    defaults = dict(STORY_DEFAULTS, stage='ended') if epicstory.is_epic(sid) else STORY_DEFAULTS
    return _filled(data if isinstance(data, dict) else {}, defaults)


def subject_of(sid):
    """The subject of the story sid in `taken` and `given_up`; None is the design stage."""
    return DESIGN if sid is None else str(sid)


def decision_key(event, subject):
    """The question of a decision in `taken`: its event and what it is about. So each prompt and each
    failed run has its own one, and a new decision for the same thing has the same one."""
    about = json.dumps(subject or {}, sort_keys=True, default=str)
    return f'{event}:{hashlib.sha256(about.encode()).hexdigest()[:12]}'


# an answer to a question of the flow ------------------------------------------------------------

def by_of(q):
    """Who answered the question q: `user`, `agent`, `auto` (the timer), else None (an open,
    cancelled or stale question, or None)."""
    return ((q or {}).get('answer') or {}).get('by')


def summary_of(q):
    """The answer summary of an answered question q, else None."""
    if not q or q.get('state') != 'answered':
        return None
    return (q.get('answer') or {}).get('summary')


def is_stop(answer):
    """True when the reply of the user is a stop word."""
    return (answer or '').strip().lower() in STOPS


def user_stops(q):
    """True when the user answered the question q with a stop word: the flow stops."""
    return by_of(q) == 'user' and is_stop(summary_of(q))


def obsolete(q):
    """True when a resume makes the answer of the question q count no more: a cancelled question, and
    an answered one with a stop word, `Keep the flow paused`, a rejected draft or a design review
    that is not `yes`. An open question never: the flow still needs it."""
    state = q.get('state')
    if state != 'answered':
        return state == 'cancelled'
    summary, answer = summary_of(q), q.get('answer') or {}
    if is_stop(summary) or summary == KEEP_PAUSED \
            or q.get('kind') == 'draft' and answer.get('action') == REJECT:
        return True
    return bool(q.get('design_review')) and summary != YES


def superseded(flow):
    """The ids of the questions whose answers count no more: `superseded` of flow.json."""
    return set((flows.load_flow(flow) or {}).get('superseded') or ())


# the marks of a timer -------------------------------------------------------------------------

def is_taken(rec, sid, key):
    """True when a timer took the recommended option of the question key of the story sid (None: the
    design stage) before."""
    return key in (((rec or {}).get('taken') or {}).get(subject_of(sid)) or ())


def answered(rec, sid, key, by):
    """In rec: what the answer to the question key of the story sid changes in `taken`. by: `auto` (a
    timer) adds the mark, `user` ends each mark of the subject, another one changes nothing. True
    when rec changed."""
    marks, name = dict(rec.get('taken') or {}), subject_of(sid)
    if by == 'user' and name in marks:
        del marks[name]
    elif by == 'auto' and key not in marks.get(name, ()):
        marks[name] = [*marks.get(name, ()), key]
    else:
        return False
    rec['taken'] = marks
    return True


def note_answer(flow, sid, key, by):
    """`answered` in the record of the flow; no write when nothing changes. The caller does it before
    it acts on the answer, so a kill never gives the timer a second try."""
    if answered(dict(read(flow) or {}), sid, key, by):
        with edit(flow) as rec:
            answered(rec, sid, key, by)


def update_story(flow, sid, taken=None, **fields):
    """Set fields in the story record of the story sid; returns a copy of the story record. taken:
    (question, who answered) of the answer that these fields act on (`answered`)."""
    if fields.get('stage', STORY_STAGES[0]) not in STORY_STAGES:
        raise ValueError(f"bad story stage {fields['stage']!r}: use {', '.join(STORY_STAGES)}")
    with edit(flow) as rec:
        if not isinstance(rec.get('stories'), dict):
            rec['stories'] = {}
        saved = story(rec, sid)
        saved.update(fields)
        rec['stories'][sid] = saved
        if taken:
            answered(rec, sid, *taken)
    return story(rec, sid)


def stage_progress(story, **entries):
    """The field `progress` of a story record with new entries, for the write of its end stage."""
    return {**STORY_DEFAULTS['progress'], **story['progress'], **entries}


def change(rec, sid):
    """The progress of the change requests of the story sid in the record rec, with each field (a
    new copy)."""
    data = ((rec or {}).get('changes') or {}).get(sid)
    return _filled(data if isinstance(data, dict) else {}, CHANGE_DEFAULTS)


def update_change(flow, sid, **fields):
    """Set fields in the change progress of the story sid; returns a copy of it."""
    if fields.get('phase') not in (None, *CHANGE_PHASES):
        raise ValueError(f"bad change phase {fields['phase']!r}: use {', '.join(CHANGE_PHASES)}")
    with edit(flow) as rec:
        if not isinstance(rec.get('changes'), dict):
            rec['changes'] = {}
        saved = change(rec, sid)
        saved.update(fields)
        rec['changes'][sid] = saved
    return change(rec, sid)


def commit(rec, sha):
    """The CI record of the commit sha in the record rec, with each field, or None when it has
    none."""
    data = ((rec or {}).get('commits') or {}).get(sha)
    return _filled(data, COMMIT_DEFAULTS) if isinstance(data, dict) else None


def update_commit(flow, sha, entry):
    """Write the CI record of the commit sha; returns it with each field."""
    with edit(flow) as rec:
        if not isinstance(rec.get('commits'), dict):
            rec['commits'] = {}
        rec['commits'][sha] = entry
    return commit(rec, sha)


def alive(rec):
    """True while the conductor of the record lives: its pid lives and has the same start token."""
    pid = (rec or {}).get('pid')
    return bool(pid) and not common.owner_gone(pid, rec.get('token'))


def locked(flow):
    """True while a live process holds the process lock of the conductor of the flow (also one
    that started a moment ago and did not write its pid into the record yet)."""
    owner = common.lock_owner(common.flow_dir(flow) / PROCESS_LOCK)
    return bool(owner and owner[1]) and not common.owner_gone(owner[1], owner[3])


def pending(flow, finished, info=None):
    """The record when the conductor of the flow has work left, live or not, else None: an
    active flow with work (`simplestory.has_work`: also a simple flow that is published but not
    closed), and a record that is not `done` or `stopped` and that the watchdog did not give up
    (`refused`).

    finished: `flowdone.flow_finished` of the flow; info: its flow.json, when the caller has it.
    """
    info = info if info is not None else flows.load_flow(flow)
    if not simplestory.has_work(info, finished):
        return None
    rec = read(flow)
    if rec is None or rec.get('state') in FINAL or rec.get('refused'):
        return None
    return rec


def owns(flow, finished, info=None):
    """True when the conductor owns the work of the flow: its record is not `done` or `stopped` (a
    live or lost conductor, also one that the watchdog gave up: `refused`, the end pass then ends the
    flow). No chat worker starts for a part of such a flow. A lost conductor gives `flow recover` one
    item (the command that starts it again); the watchdog also starts it."""
    info = info if info is not None else flows.load_flow(flow)
    if not simplestory.has_work(info, finished):
        return False
    rec = read(flow)
    return rec is not None and rec.get('state') not in FINAL


def restart_due(flow, finished, info=None):
    """True when the conductor of the flow must start again: `pending`, and no conductor lives
    (no live pid with its start token, no live holder of the process lock)."""
    rec = pending(flow, finished, info)
    return rec is not None and not alive(rec) and not locked(flow)


def progress_mark(rec):
    """The step fields of the record as one text."""
    return json.dumps({key: rec.get(key) for key in PROGRESS}, sort_keys=True, default=str)


def count_restart(flow):
    """Count a watchdog start of the conductor, before the start. False when `conductor_retries`
    starts in a row changed no step field: the problem is written first, then the record gets
    `refused`, and nothing restarts it. A kill between the two writes no second problem."""
    limit = retry.limit('conductor', 'retries', flow)
    with edit(flow) as rec:
        mark = progress_mark(rec)
        restarts = (rec.get('restarts') or 0) if rec.get('restart_mark') == mark else 0
        if restarts >= limit:
            why = f'the watchdog started the conductor {restarts} times with no progress'
            retry.problem(flow, RESTARTS, 'flow', hashlib.sha256(mark.encode()).hexdigest()[:16],
                          why, skipped='the rest of the flow',
                          action=f'AP flow conduct --flow {flow}')
            common.crash_point('conductor.refused')
            rec['refused'] = why
        else:
            rec.update(restarts=restarts + 1, restart_mark=mark)
    return not rec.get('refused')


def solve_restarts(flow):
    """When the record of the conductor is final, each open problem of `count_restart` is solved. Not
    after the end pass (`refused`): no conductor ended the flow."""
    rec = read(flow) or {}
    if rec.get('state') not in FINAL or rec.get('refused'):
        return
    for pid, note in retry.problems(flow).items():
        if (note['class'], note['state']) == (RESTARTS, retry.OPEN):
            retry.solved(flow, pid, 'the conductor ended')

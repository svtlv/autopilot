"""The facts of the driver on the message bus: what each story and each side task of a flow does.

    flow.json, conductor.json, side.json ──► stories ──► owed ◄── bus.json: the facts in the log
                                               │
                                               ▼  one after the other
             busstore.post ──► crash point `bus.posted` ──► the mark in bus.json
             live record: written at a start and at each stage, removed at the end
                                               │  then, with no lock of the flow
                                               ▼
             busoverlap.tell ◄── the live records of the other stories of the repository

Note: the driver posts only the difference between the records of the flow and `bus.json`. The key of
a fact comes from the records, so a kill between the post and the mark posts nothing again. A story
whose files were read then learns which live story changes the same file.

Rules:
- The conductor calls `sync` after each pass, and `cli.main` calls `after` at the end of each command.
- The supervisor calls `refresh` while a session of the story works (`check_overlap`): the files change
  between two stages too. `refresh` is a `sync`, then a new read of the files of this one story.
- The bus is help only: `sync` and `refresh` raise nothing and print nothing on stdout. A new problem
  gives one line on stderr. The next try comes RETRY_S later.
- A cycle is the work of a story from its start to its end. A story that starts again gets a new one.
  A story that merges after its end (`blocked`, then the last look) gets a second end in its cycle.
- A stage that the story had for a short time only is in the `trail` of conductor.json. The stage
  `ended` is no stage fact: the end fact says it.
- A story that never started gets no fact, and so does one that ended before its record had a trail
  (an older CLI): it is no news.
- `sync` reads Git only when a fact is due, or when the story got another work place. `refresh` reads it
  at each call for a live story. A read that fails keeps the values of the live record. No read takes
  the index lock of the folder (`busgit`): an agent works there.
- Each write of a live record holds LOCK. With it, the writer reads the records and `bus.json` again: so
  no late write brings back the record of a story that ended.
- After a good read of the files of a live story, the driver compares them with the other live records
  of the channel (`_compare`). It skips a story that ended or stopped, as the records of its flow say,
  and one that works in the same folder: Git cannot tell which of the two wrote a file. A plan file
  does not count. A kill before the compare loses it: the next read of the files compares again.
- The driver copies the repository configs into each worktree. Such a copy is no work of the story:
  one with no commit (`busgit.changed`), or one that equals the file of the checkout
  (`_live_record`).

A side task (`side`) is a story with the id `s<N>` (`_side_stories`):
- It is live while it is `running` or `ended`, and its result is `done` or `stopped`. An `ended` task
  of a stopped or `done` flow counts as ended, with that result.
- It has no stage fact: its stage is the word WORKING. Its facts hold no title and no text of the
  brief. Its trail is WORKING once it ran (`ran`), so a start that did not go out is not lost.
- A worktree task works in its folder, on its branch, from its `base_sha`, and its channel is its
  repository. A task with `--dir` or with no work place has no folder and no files.
- The baseline of a SIMPLE flow does not apply to it.

`bus.json` of the flow folder (in the state mirror) holds {stories: {story id: mark}, fault}:

    cycle   the number of starts                   end     the result of this cycle, or null
    seen    how many trail entries are posted      place   where the story worked (`Story.place`)
    stage   the last posted stage                  fault   {t, text}: the last problem of the bus

Layer: it imports `busgit`, `busoverlap`, `busstore`, `common`, `conductrec`, `epicstory`,
`flowdone`, `flows`, `gate`, `gitpath`, `guard`, `layout`, `place`, `side`, `simplestory` and
`worktree`. `busagent`, `buscli`, `busside`, `busview`, `cli`, `conductor`, `sidecli` and
`supervisor/progress.py` import it.
"""
import contextlib
from pathlib import Path
import sys
from typing import NamedTuple, Optional

from . import (
    busgit, busoverlap, busstore, common, conductrec, epicstory, flowdone, flows, gate, gitpath,
    guard, layout, place, side, simplestory, worktree)

MARKS = 'bus.json'
LOCK = 'bus.lock'  # in the flow folder: one process at a time posts the facts of a flow
RETRY_S = 60  # after a failed post
START, STAGE, END = 'start', 'stage', 'end'  # the field `fact`
MERGED, FAILED, BLOCKED, STOPPED = 'merged', 'failed', 'blocked', 'stopped'
ENDED = 'ended'  # the stage of a story that ended, and the result when no record says more
MERGE = 'merge'  # the stage of the last look at a blocked story: it is no new start
WAITING = ('queued', 'merging')  # an ended story in one of these step states did not start again
WORKING = 'working'  # the stage of a side task
TITLE_CHARS = 200
TEXTS = {START: 'the story starts in the stage {}', STAGE: 'the story goes to the stage {}',
         END: 'the story ended: {}'}
SIDE_TEXTS = {START: 'the side task starts', END: 'the side task ended: {}'}
NEW_MARK = {'cycle': 0, 'seen': 0, 'stage': None, 'end': None, 'place': None}


class Story(NamedTuple):
    """What the records of the flow say about one story now."""
    id: str
    trail: list  # its stages in order
    stage: Optional[str]  # its stage now
    result: Optional[str]  # `result_of`
    started: bool
    waits: bool  # its step is in WAITING
    place: list  # the folder, the branch and the run session that the records name
    side_work: Optional[dict] = None  # of a side task: its worktree or {}; None for a story


class Fact(NamedTuple):
    """One fact that the log does not have yet."""
    fact: str  # START, STAGE or END
    value: str  # the stage, or the result of an end
    key: str  # below `<flow>/<story>/`
    mark: dict  # the mark of the story after the post


# what the records say ----------------------------------------------------------------------------

def _flow_end(info, record):
    """STOPPED or `done` when the whole flow has no more work, else None."""
    state, conductor = info.get('state'), (record or {}).get('state')
    # a takeover (`flow rebuild`) leaves the state `paused`, and nothing resumes this flow again
    if STOPPED in (state, conductor) or info.get('taken_over') \
            or state == 'stopping' and not (info.get('stop') or {}).get('after_task'):
        return STOPPED
    # `flowdone.reopen` opens the flow only, not the record
    return flows.DONE if state == flows.DONE or conductor in conductrec.FINAL else None


def result_of(info, record, story):
    """How the story ended, or None while it is live (also in a paused flow, and while a decision
    works on its merge conflict). info: flow.json; record: conductor.json or None; story: its id."""
    end = _flow_end(info, record)
    if simplestory.is_virtual(info, story):
        if end == flows.DONE and info.get('result') == flowdone.INCOMPLETE:
            return flowdone.INCOMPLETE
        return end
    step = (info.get('steps') or {}).get(story) or {}
    final = (record or {}).get('state') in conductrec.FINAL
    if step.get('state') == 'done':
        return MERGED
    if step.get('state') == FAILED:
        return FAILED
    if step.get('state') == BLOCKED and (
            record is None or final or not flowdone.conflicted(step)):
        return BLOCKED
    if end == STOPPED:
        return STOPPED
    return ENDED if end or conductrec.story(record, story)['stage'] == ENDED else None


def _side_stories(info, record):
    """The `Story` of each side task of the flow. `side.mark_stopped` leaves an `ended` task, so the
    end of the whole flow ends it here."""
    end, out = _flow_end(info, record), []
    for sid, task in side.tasks_of(info['flow']).items():
        state, work = task.get('state'), task.get('work') or {}
        if work.get('kind') != 'worktree':
            work = {}  # `--dir`, or no work place: no folder and no files
        out.append(Story(
            id=sid, trail=[WORKING] if task.get('ran') else [], stage=WORKING,
            result={'done': flows.DONE, 'stopped': STOPPED, 'ended': end}.get(state),
            started=state != 'starting', waits=False,
            place=[work.get('path'), work.get('branch'), None], side_work=work))
    return out


def stories(info, record):
    """The `Story` of each story and each side task of the flow, not of the virtual story `epic`."""
    saved, trails = (record or {}).get('stories') or {}, (record or {}).get('trail') or {}
    simple, steps = simplestory.is_simple(info), info.get('steps') or {}
    if simple:  # the flow holds what a step holds for the story of an epic
        run = info.get('run') or {}
        steps = {simplestory.SIMPLE_ID: {'worktree': run.get('path'), 'branch': run.get('branch')}} \
            if simplestory.SIMPLE_ID in saved else {}
    out = []
    for sid, step in steps.items():
        story, state = conductrec.story(record, sid), step.get('state') or 'queued'
        out.append(Story(
            id=sid, trail=list(trails.get(sid) or ()),
            stage=story['stage'] if sid in saved else state,
            result=result_of(info, record, sid),
            started=bool(simple or step.get('worktree') or story['plan_session']
                         or story['run_session']),
            waits=not simple and state in WAITING,
            place=[step.get('worktree'), step.get('branch'), story['run_session']]))
    return [*out, *_side_stories(info, record)]


def find(flow, sid):
    """(flow.json, conductor.json, the `Story` sid): None for each one that is not there."""
    info = flows.load_flow(flow)
    record = info and conductrec.read(flow)
    found = stories(info, record) if info else ()
    return info, record, next((story for story in found if story.id == sid), None)


def _live_of(flow, sid):
    """The live record of the story sid of the flow, or {}."""
    return next((live for live in busstore.live() if (live['flow'], live['story']) == (flow, sid)),
                {})


def side_place(flow, sid):
    """(repository, channel) of the side task sid. FlowError: the flow does not have it."""
    info, record, story = find(flow, sid)
    if story is None:
        raise flows.FlowError(f'unknown address {flow}/{sid}: the side task is not in the flow')
    work = _work(info, record, story)
    return work['repo'], _channel(info, work, _live_of(flow, sid))


def target_channel(info, part):
    """The channel of a direct message to the part of the flow: a side task can have its own."""
    if side.ID_RE.fullmatch(part):
        return side_place(info['flow'], part)[1]
    return info.get('git_dir') or ''


def owed(mark, story):
    """The facts of the story that are not in the log, in order. mark: its mark in bus.json."""
    mark, out, count = {**NEW_MARK, **(mark or {})}, [], len(story.trail)

    def add(fact, value, key, **fields):
        mark.update(fields)
        out.append(Fact(fact, value, f"{mark['cycle']}/{key}", dict(mark)))

    def begin(stage, seen):
        add(START, stage, START, cycle=mark['cycle'] + 1, seen=seen, stage=stage, end=None)

    def live():
        return bool(mark['cycle']) and not mark['end']

    # an ended story with a result: a stage that came after its end is no new start
    news = [] if mark['end'] and story.result else list(enumerate(story.trail))[mark['seen']:]
    for index, stage in news:
        if stage == ENDED:
            if live() and index + 1 < count:  # nobody posted this end, and the story went on
                add(END, ENDED, END, seen=index + 1, end=ENDED)
        elif live():
            if stage != mark['stage']:
                add(STAGE, stage, f'{index}/{stage}', seen=index + 1, stage=stage)
        elif not (mark['end'] and stage == MERGE):
            begin(stage, index + 1)
    seen = max(count, mark['seen'])
    if story.result:
        if live():
            add(END, story.result, END, seen=seen, end=story.result)
        elif mark['end'] and story.result == MERGED != mark['end']:
            add(END, MERGED, f'{END}/{MERGED}', seen=seen, end=MERGED)
    elif not live() and (not story.waits if mark['end'] else story.started):
        begin(story.stage, seen)  # no new stage: a resume of a stopped flow, or an older record
    return out


# what the work place says ------------------------------------------------------------------------

def _session(session):
    """The session.json of a session id or folder, or {}."""
    folder = Path(session)
    if not (folder / 'session.json').is_file():
        if not common.FLOW_ID_RE.fullmatch(session):
            return {}
        folder = common.state_root() / 'sessions' / session
        if not (folder / 'session.json').is_file():
            common.on_missing(folder)  # a lost state folder: the mirror brings it back
    return common.read_dict(folder / 'session.json')


def _run_work(info, session):
    """(branch, folder, base) of the run session of a flow with no run worktree; Nones for none."""
    meta = _session(session) if session else {}
    if not (meta.get('repo') and meta.get('target') and Path(meta['repo']).is_dir()):
        return None, info.get('repo'), None
    return place.run_work(meta)[:3]


def _work(info, record, story):
    """Where the story works and what the records name: {folder, repo, branch, bases, since, commit,
    request}. The work of the story is what bases do not have, and its own commits are what since does
    not have. The folder is None for a removed worktree, and repo is the repository of the work."""
    repo = info.get('repo')
    if story.side_work is not None:
        work = story.side_work
        base = [work.get('base_sha')]
        return {'folder': work.get('path'), 'repo': work.get('repo') or repo,
                'channel': work.get(side.CHANNEL), 'branch': work.get('branch'), 'bases': base,
                'since': base, 'commit': None, 'request': None}
    if not simplestory.is_simple(info):
        step = info['steps'][story.id]
        return {'folder': step.get('worktree'), 'repo': repo, 'branch': step.get('branch'),
                'bases': [step.get('base')],
                'since': [step.get('forked_from') or step.get('base')],
                'commit': step.get('published_sha'), 'request': step.get('pr')}
    run, published = info.get('run') or {}, info.get('publish') or {}
    session = conductrec.story(record, story.id)['run_session'] or published.get('session')
    branch, folder, base = (run.get('branch'), run.get('path'), run.get('base')) if run \
        else _run_work(info, session)
    # a run in the checkout can go on with a branch that had commits before the flow
    bases = [base or info.get('base_branch'), info.get('start_commit')]
    branch = run.get('branch') or (info.get('no_request') or {}).get('branch') or branch
    return {'folder': folder, 'repo': repo, 'branch': branch, 'bases': bases, 'since': bases,
            'commit': (published.get('proof') or {}).get('head'), 'request': published.get('pr')}


def config_files(flow, info):
    """The runner config files that can name a secret of a flow: of its repository, of each work
    folder of its record and of each session, also with `--config-dir`. A story branch can have its
    own config, and so can the worktree, the repository or the `--dir` folder of a side task. info:
    flow.json, or None. A removed folder gives no file."""
    info = info or {}
    runs = [(folder, ()) for folder in (
        info.get('repo'), (info.get('run') or {}).get('path'), epicstory.worktree_of(info),
        *(step.get('worktree') for step in (info.get('steps') or {}).values()))]
    for task in side.tasks_of(flow).values() if info else ():
        work = task.get('work') or {}
        if work.get('kind') == 'worktree':
            runs += [(work.get('path'), ()), (work.get('repo'), ())]
        elif work.get('kind') == 'dir' and work.get('path'):  # also of the repository around it
            runs += [(top, ()) for top in (work['path'], *gitpath.checkout_tops(work['path']))]
    for sid, meta in guard.session_metas().items():
        if meta.get('flow') == flow:
            state = common.read_dict(common.state_root() / 'sessions' / sid / 'state.json')
            runs += [(folder, meta.get('cli_args') or ())
                     for folder in (meta.get('repo'), state.get('resumed_in'))]
    return {path for folder, args in runs if folder for path in gate.config_paths(folder, args)}


def ending(flow, sid):
    """{result, branch, request} of a story that ended, as the records say it. None for a live story
    and for an id that is no story. A value that holds a secret is hidden, as in the log."""
    info, record, story = find(flow, sid)
    if story is None or story.result is None:
        return None
    work = _work(info, record, story)
    ended = {'result': story.result, 'branch': work['branch'], 'request': work['request']}
    busstore.hide(ended, info.get('repo'), config_files(flow, info))
    return ended


def _channel(info, work, old):
    """The common Git folder of the repository of the work: files of two repositories never compare.
    old: the live record before or {}. It and the side record (work) keep the answer for a
    repository that is gone. With neither of them, the answer is '': never the channel of the flow."""
    if work['repo'] == info.get('repo'):
        return info.get('git_dir') or ''
    return work.get('channel') or str(common.git_common_dir(work['repo']) or '') \
        or old.get('channel') or ''


def _live_record(info, story, work, old, started):
    """(the new live record of the story, True when Git gave its files). old: the record before, or
    {}. started: the time of a start that is due now, or None."""
    t, folder = common.now(), work['folder']
    there = bool(folder) and Path(folder).is_dir()
    names = busgit.changed(folder, work['bases']) if there else None
    seen = old.get('files') if isinstance(old.get('files'), dict) else {}
    if names is not None:
        # the checkout of the user: a side task never works there
        if simplestory.is_simple(info) and story.side_work is None and not info.get('run'):
            before = info.get('baseline') or {}
            names = [name for name in names if name not in before
                     or worktree.file_state(Path(folder) / name) != before[name]]
        elif work['repo']:  # a config copy that an agent or the driver committed
            names = [name for name in names if not place.is_config(name)
                     or worktree.file_state(Path(folder) / name)
                     != worktree.file_state(Path(work['repo']) / name)]
        # the old record has the names as the bus stores them: `[hidden]` for one with a secret
        stored = busstore.safe_names(names, info.get('repo'), config_files(info['flow'], info))
        seen = {name: seen.get(old_name, t) for name, old_name in zip(names, stored)}
    head = busgit.read(folder, 'rev-parse', '--verify', '-q', 'HEAD') if there else None
    here = busgit.read(folder, 'symbolic-ref', '--short', '-q', 'HEAD') \
        if there and not work['branch'] else None
    return {'flow': info['flow'], 'story': story.id, 'channel': _channel(info, work, old),
            'stage': story.stage, 'branch': work['branch'] or here or old.get('branch'),
            'request': work['request'] or old.get('request'),
            'commit': head or old.get('commit') or work['commit'],
            'started': started or old.get('started') or t, 't': t, 'files': seen}, names is not None


def _end_fields(info, work, record, old):
    """The fields that only an end fact has: the commit and the files of the story."""
    commit = work['commit']
    if not commit and simplestory.is_simple(info) and record['branch'] and work['repo']:
        commit = busgit.read(work['repo'], 'rev-parse', '--verify', '-q',
                             f"refs/heads/{record['branch']}^{{commit}}")
    commit = commit or record['commit']
    names = list(dict.fromkeys([*busgit.own_files(work['repo'], work['since'], commit),
                                *record['files'], *(old.get('files') or ())]))
    return {'commit': commit, 'files': names[:busstore.MAX_FILES],
            'more': len(names[busstore.MAX_FILES:])}


# the posts ---------------------------------------------------------------------------------------

def _title(info, story):
    return common.one_line(simplestory.step_of(info, story.id).get('title'))[:TITLE_CHARS]


def _read(flow):
    """(flow.json, conductor.json, bus.json) of the flow; a lost bus.json comes back first."""
    info = flows.load_flow(flow)
    if info is None:
        return None, None, {}
    record, path = conductrec.read(flow), common.flow_dir(flow) / MARKS
    if not path.exists() and stories(info, record):
        common.on_lost(path)
    marks = common.read_dict(path)
    if not isinstance(marks.get('stories'), dict):
        marks['stories'] = {}
    return info, record, marks


def _is_live(story, mark):
    """True for a story that did not end, and whose start is in the log. mark: its mark or {}."""
    return story.result is None and bool(mark.get('cycle')) and not mark.get('end')


def _due(info, record, marks):
    """[(story, its facts)] of each story with a fact to post or with another work place."""
    out = []
    for story in stories(info, record):
        mark = marks['stories'].get(story.id) or {}
        facts = owed(mark, story)
        moved = _is_live(story, mark) and mark.get('place') != story.place
        if facts or moved:
            out.append((story, facts))
    return out


def _settled(flow, sid):
    """(flow.json, conductor.json, the `Story` sid) of a live story with nothing to post, else None. A
    story with a fact to post gets its new read from `sync`."""
    info, record, marks = _read(flow)
    if info is None or _waits(marks) or sid in [story.id for story, _ in _due(info, record, marks)]:
        return None
    return next(((info, record, story) for story in stories(info, record)
                 if story.id == sid and _is_live(story, marks['stories'].get(sid) or {})), None)


def _look(info, record, story, started=None):
    """Read the files of the story, and write its live record when it is live. The caller holds LOCK.
    (`_work`, the live record before or {}, the new one, `config_files`, True when Git gave the
    files)."""
    flow = info['flow']
    old = _live_of(flow, story.id)
    work = _work(info, record, story)
    live, read = _live_record(info, story, work, old, started)
    configs = config_files(flow, info)
    if story.result is None:
        busstore.write_live(live, info.get('repo'), configs)
    return work, old, live, configs, read


def _post(info, record, marks, story, facts):
    """Post the facts of one story. Each mark comes after its post, and the end removes the live
    record before its mark: a kill repeats the step, and the key posts nothing again. True when the
    live record of a live story has the files of now."""
    flow, repo = info['flow'], info.get('repo')
    texts, title = (TEXTS, _title(info, story)) if story.side_work is None else (SIDE_TEXTS, '')
    starts = any(fact.fact == START for fact in facts)
    work, old, live, configs, read = _look(info, record, story, common.now() if starts else None)
    for fact in facts:
        text = texts[fact.fact].format(fact.value)
        ends = fact.fact == END
        busstore.post({
            'channel': live['channel'], 'author': f'{flow}/{story.id}', 'kind': busstore.FACT,
            'text': f'{text} ({title})' if title and fact.fact != STAGE else text,
            'fact': fact.fact, 'flow': flow, 'story': story.id, 'stage': fact.mark['stage'],
            'result': fact.value if ends else None, 'branch': live['branch'],
            'request': live['request'],
            **(_end_fields(info, work, live, old) if ends else {}),
        }, key=f'{flow}/{story.id}/{fact.key}', repo=repo, configs=configs)
        common.crash_point('bus.posted')
        if ends and story.result:
            busstore.remove_live(flow, story.id)
        _save(flow, marks, story.id, dict(fact.mark, place=story.place))
    if not facts:
        _save(flow, marks, story.id, dict(marks['stories'][story.id], place=story.place))
    return read and story.result is None


def _save(flow, marks, sid, mark):
    marks.pop('fault', None)  # the bus works again
    marks['stories'][sid] = mark
    common.write_json(common.flow_dir(flow) / MARKS, marks)


def _waits(marks):
    """True for RETRY_S after a failed post."""
    fault = marks.get('fault')
    return isinstance(fault, dict) and 0 <= common.now() - (fault.get('t') or 0) < RETRY_S


@contextlib.contextmanager
def _lock(flow):
    """The lock of the facts of the flow for the with block. It gives False, with no lock, when another
    process holds it for a long time: that process posts them."""
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(common.file_lock(common.flow_dir(flow) / LOCK,
                                                 wait=busstore.LOCK_WAIT_S))
            held = True
        except common.LockTimeout:
            held = False
        yield held


@contextlib.contextmanager
def _guarded(flow):
    """The with block raises nothing: a problem of the bus goes to `_fault`."""
    try:
        yield
    except (Exception, SystemExit) as exc:
        with contextlib.suppress(Exception, SystemExit):
            _fault(flow, exc)


def _fault(flow, exc):
    """Keep the problem in bus.json, for the next process too, and say a new one on stderr."""
    text = common.one_line(f'{type(exc).__name__}: {exc}')[:300]
    marks = _read(flow)[2]
    known = (marks.get('fault') or {}).get('text')
    marks['fault'] = {'t': common.now(), 'text': text}
    common.write_json(common.flow_dir(flow) / MARKS, marks)
    if text != known:
        print(f'autopilot: the message bus has a problem, and the flow {flow} goes on without it: '
              f'{text}', file=sys.stderr)


# the compare -------------------------------------------------------------------------------------

def _compared(live, plans):
    """The story of a live record for `busoverlap.tell`. plans: the plans folder."""
    files = live.get('files')
    return {'address': f"{live['flow']}/{live['story']}", 'started': live.get('started') or 0,
            'files': busoverlap.counted(files if isinstance(files, dict) else {}, plans)}


def _at_work(live):
    """`_work` of the story of a live record, or None when the records of its flow say that the story
    ended, or when they do not have it."""
    info, record, story = find(live['flow'], live['story'])
    return None if story is None or story.result else _work(info, record, story)


def _compare(flow, sids):
    """Tell each story of sids, and each other live story of its repository, that they change the same
    file. It reads the live records again: with no lock, another process can change them."""
    board = [live for live in busstore.live() if live.get('channel')]
    for mine in board:
        if mine['flow'] != flow or mine['story'] not in sids:
            continue
        work = _at_work(mine)
        if work is None:
            continue
        plans = layout.plans_dir(work['repo'])[0]
        compared = _compared(mine, plans)
        for live in board:
            other = _compared(live, plans)
            if live is mine or live['channel'] != mine['channel'] \
                    or not compared['files'].keys() & other['files'].keys():
                continue
            found = _at_work(live)
            if found and not gitpath.same(work['folder'], found['folder']):
                busoverlap.tell(compared, other, mine['channel'], work['repo'])


def sync(flow):
    """Post each fact of the flow that the log does not have, then compare the files that it read. It
    never raises."""
    with _guarded(flow):
        info, record, marks = _read(flow)
        if info is None or _waits(marks) or not _due(info, record, marks):
            return
        with _lock(flow) as held:
            if not held:
                return
            info, record, marks = _read(flow)
            read = [story.id for story, facts in _due(info, record, marks)
                    if _post(info, record, marks, story, facts)]
        if read:
            _compare(flow, read)  # the flow lock is free: another flow can hold the lock of the marks


def refresh(flow, sid):
    """`sync`, then read the files of the live story sid again, write its live record and compare them.
    Nothing for a story that is not live. It never raises."""
    sync(flow)
    with _guarded(flow):
        if not _settled(flow, sid):  # with no lock first: the lock makes a missing folder of the flow
            return
        with _lock(flow) as held:
            found = held and _settled(flow, sid)
            read = found and _look(*found)[-1]
        if read:
            _compare(flow, [sid])


def after(args):
    """`sync` for each flow that the command args named: its `--flow` ids, then the flow of its
    session. Nothing for a hook and for a hidden command of the driver."""
    with contextlib.suppress(Exception):
        if args.cmd == 'hook' or args.cmd.startswith('_'):
            return
        named, session = getattr(args, 'flow', None), getattr(args, 'session', None)
        found = [named] if isinstance(named, str) else list(named or ())
        if isinstance(session, str):
            found.append(_session(session).get('flow'))
        for flow in dict.fromkeys(filter(None, found)):
            sync(flow)

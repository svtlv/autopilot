"""The facts of the driver on the message bus: what each story of a flow does.

    flow.json, conductor.json ──► stories ──► owed ◄── bus.json: the facts that are in the log
                                               │
                                               ▼  one after the other
             busstore.post ──► crash point `bus.posted` ──► the mark in bus.json
             live record: written at a start and at each stage, removed at the end

Note: the driver posts only the difference between the records of the flow and `bus.json`. The key of
a fact comes from the records, so a kill between the post and the mark posts nothing again.

Rules:
- The conductor calls `sync` after each pass, and `cli.main` calls `after` at the end of each command.
- The bus is help only: `sync` raises nothing and prints nothing on stdout. A new problem gives one
  line on stderr. The next try comes RETRY_S later.
- A cycle is the work of a story from its start to its end. A story that starts again gets a new one.
  A story that merges after its end (`blocked`, then the last look) gets a second end in its cycle.
- A stage that the story had for a short time only is in the `trail` of conductor.json. The stage
  `ended` is no stage fact: the end fact says it.
- A story that never started gets no fact, and so does one that ended before its record had a trail
  (an older CLI): it is no news.
- Git is read only when a fact is due, or when the story got another work place. A read that fails
  keeps the values of the live record.

`bus.json` of the flow folder (in the state mirror) holds {stories: {story id: mark}, fault}:

    cycle   the number of starts                   end     the result of this cycle, or null
    seen    how many trail entries are posted      place   where the story worked (`Story.place`)
    stage   the last posted stage                  fault   {t, text}: the last problem of the bus

Layer: it imports `busstore`, `common`, `conductrec`, `epicstory`, `flowdone`, `flows`, `gate`,
`guard`, `place`, `simplestory` and `worktree`. `busagent`, `buscli`, `busview`, `cli` and
`conductor` import it.
"""
import contextlib
from pathlib import Path
import sys
from typing import NamedTuple, Optional

from . import (busstore, common, conductrec, epicstory, flowdone, flows, gate, guard, place,
               simplestory, worktree)

MARKS = 'bus.json'
LOCK = 'bus.lock'  # in the flow folder: one process at a time posts the facts of a flow
RETRY_S = 60  # after a failed post
GIT_S = 30  # for one Git read
START, STAGE, END = 'start', 'stage', 'end'  # the field `fact`
MERGED, FAILED, BLOCKED, STOPPED = 'merged', 'failed', 'blocked', 'stopped'
ENDED = 'ended'  # the stage of a story that ended, and the result when no record says more
MERGE = 'merge'  # the stage of the last look at a blocked story: it is no new start
WAITING = ('queued', 'merging')  # an ended story in one of these step states did not start again
MAX_FILES = 500  # the file names of an end fact
TITLE_CHARS = 200
TEXTS = {START: 'the story starts in the stage {}', STAGE: 'the story goes to the stage {}',
         END: 'the story ended: {}'}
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


class Fact(NamedTuple):
    """One fact that the log does not have yet."""
    fact: str  # START, STAGE or END
    value: str  # the stage, or the result of an end
    key: str  # below `<flow>/<story>/`
    mark: dict  # the mark of the story after the post


# what the records say ----------------------------------------------------------------------------

def result_of(info, record, story):
    """How the story ended, or None while it is live (also in a paused flow, and while a decision
    works on its merge conflict). info: flow.json; record: conductor.json or None; story: its id."""
    state, conductor = info.get('state'), (record or {}).get('state')
    final = conductor in conductrec.FINAL  # `flowdone.reopen` opens the flow only, not the record
    # a takeover (`flow rebuild`) leaves the state `paused`, and nothing resumes this flow again
    stopped = STOPPED in (state, conductor) or bool(info.get('taken_over')) \
        or state == 'stopping' and not (info.get('stop') or {}).get('after_task')
    if simplestory.is_virtual(info, story):
        if stopped:
            return STOPPED
        if state == flows.DONE or final:
            return flowdone.INCOMPLETE if info.get('result') == flowdone.INCOMPLETE else 'done'
        return None
    step = (info.get('steps') or {}).get(story) or {}
    if step.get('state') == 'done':
        return MERGED
    if step.get('state') == FAILED:
        return FAILED
    if step.get('state') == BLOCKED and (
            record is None or final or not flowdone.conflicted(step)):
        return BLOCKED
    if stopped:
        return STOPPED
    over = final or state == flows.DONE or conductrec.story(record, story)['stage'] == ENDED
    return ENDED if over else None


def stories(info, record):
    """The `Story` of each story of the flow, not of the virtual story `epic`."""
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
    return out


def find(flow, sid):
    """(flow.json, conductor.json, the `Story` sid): None for each one that is not there."""
    info = flows.load_flow(flow)
    record = info and conductrec.read(flow)
    found = stories(info, record) if info else ()
    return info, record, next((story for story in found if story.id == sid), None)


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


# what Git says -----------------------------------------------------------------------------------

def _git(folder, *argv):
    """The output of a Git read in folder, or None."""
    code, out = common.run_quiet(['git', *argv], cwd=str(folder), timeout=GIT_S, stderr=False)
    return out if code == 0 else None


def _names(out):
    return worktree.without_runner(name for name in (out or '').split('\0') if name)


def _known(folder, names):
    """The names that Git can read here. The branch of a base can be on the remote only: it must not
    end the read of the other one."""
    names = [name for name in names if name]
    return names if len(names) < 2 else [
        name for name in names
        if _git(folder, 'rev-parse', '--verify', '-q', f'{name}^{{commit}}')]


def _changed(folder, bases):
    """The files that differ from the newest commit that `HEAD` shares with one of bases, and the
    untracked ones; None when Git cannot say it. With no such commit, only the files with no commit."""
    bases = _known(folder, bases)
    since = bases and _git(folder, 'merge-base', 'HEAD', *bases) or 'HEAD'
    tracked = _git(folder, 'diff', '--name-only', '--no-renames', '-z', since, '--')
    new = _git(folder, 'ls-files', '--others', '--exclude-standard', '-z')
    return None if tracked is None or new is None \
        else list(dict.fromkeys([*_names(tracked), *_names(new)]))


def _own_files(repo, bases, head):
    """The files of the own commits of a story, which no one of bases has: no file of a merge into its
    branch."""
    bases = _known(repo, bases) if repo and head else ()
    if not bases:
        return []
    out = _git(repo, 'log', '--no-show-signature', '--first-parent', '--no-merges', '--no-renames',
               '--name-only', '--format=', '-z', head, '--not', *bases, '--')
    return list(dict.fromkeys(_names(out)))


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
    """Where the story works and what the records name: {folder, branch, bases, since, commit,
    request}. The work of the story is what bases do not have, and its own commits are what since does
    not have. The folder is None for a removed worktree."""
    if not simplestory.is_simple(info):
        step = info['steps'][story.id]
        return {'folder': step.get('worktree'), 'branch': step.get('branch'),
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
    return {'folder': folder, 'branch': branch, 'bases': bases, 'since': bases,
            'commit': (published.get('proof') or {}).get('head'), 'request': published.get('pr')}


def config_files(flow, info):
    """The runner config files that can name a secret of a flow: of its repository, of each work
    folder of its record and of each session, also with `--config-dir`. A story branch can have its
    own config. info: flow.json, or None. A removed folder gives no file."""
    info = info or {}
    runs = [(folder, ()) for folder in (
        info.get('repo'), (info.get('run') or {}).get('path'), epicstory.worktree_of(info),
        *(step.get('worktree') for step in (info.get('steps') or {}).values()))]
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


def _live_record(info, story, work, old, started):
    """The new live record of the story. old: the one before, or {}. started: the time of a start
    that is due now, or None."""
    t, folder = common.now(), work['folder']
    there = bool(folder) and Path(folder).is_dir()
    names = _changed(folder, work['bases']) if there else None
    seen = old.get('files') if isinstance(old.get('files'), dict) else {}
    if names is not None:
        if simplestory.is_simple(info) and not info.get('run'):  # the checkout of the user
            before = info.get('baseline') or {}
            names = [name for name in names if name not in before
                     or worktree.file_state(Path(folder) / name) != before[name]]
        seen = {name: seen.get(name, t) for name in names}
    head = _git(folder, 'rev-parse', '--verify', '-q', 'HEAD') if there else None
    here = _git(folder, 'symbolic-ref', '--short', '-q', 'HEAD') \
        if there and not work['branch'] else None
    return {'flow': info['flow'], 'story': story.id, 'channel': info.get('git_dir') or '',
            'stage': story.stage, 'branch': work['branch'] or here or old.get('branch'),
            'request': work['request'] or old.get('request'),
            'commit': head or old.get('commit') or work['commit'],
            'started': started or old.get('started') or t, 't': t, 'files': seen}


def _end_fields(info, work, record, old):
    """The fields that only an end fact has: the commit and the files of the story."""
    commit = work['commit']
    if not commit and simplestory.is_simple(info) and record['branch'] and info.get('repo'):
        commit = _git(info['repo'], 'rev-parse', '--verify', '-q',
                      f"refs/heads/{record['branch']}^{{commit}}")
    commit = commit or record['commit']
    names = list(dict.fromkeys([*_own_files(info.get('repo'), work['since'], commit),
                                *record['files'], *(old.get('files') or ())]))
    return {'commit': commit, 'files': names[:MAX_FILES], 'more': len(names[MAX_FILES:])}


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


def _due(info, record, marks):
    """[(story, its facts)] of each story with a fact to post or with another work place."""
    out = []
    for story in stories(info, record):
        mark = marks['stories'].get(story.id) or {}
        facts = owed(mark, story)
        live = story.result is None and mark.get('cycle') and not mark.get('end')
        moved = live and mark.get('place') != story.place
        if facts or moved:
            out.append((story, facts))
    return out


def _post(info, record, marks, story, facts):
    """Post the facts of one story. Each mark comes after its post, and the end removes the live
    record before its mark: a kill repeats the step, and the key posts nothing again."""
    flow, repo, title = info['flow'], info.get('repo'), _title(info, story)
    old = next((live for live in busstore.live()
                if (live['flow'], live['story']) == (flow, story.id)), {})
    work = _work(info, record, story)
    live = _live_record(info, story, work, old,
                        common.now() if any(fact.fact == START for fact in facts) else None)
    configs = config_files(flow, info)
    if story.result is None:
        busstore.write_live(live, repo, configs)
    for fact in facts:
        text = TEXTS[fact.fact].format(fact.value)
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


def _save(flow, marks, sid, mark):
    marks.pop('fault', None)  # the bus works again
    marks['stories'][sid] = mark
    common.write_json(common.flow_dir(flow) / MARKS, marks)


def _waits(marks):
    """True for RETRY_S after a failed post."""
    fault = marks.get('fault')
    return isinstance(fault, dict) and 0 <= common.now() - (fault.get('t') or 0) < RETRY_S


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


def sync(flow):
    """Post each fact of the flow that the log does not have. It never raises."""
    try:
        info, record, marks = _read(flow)
        if info is None or _waits(marks) or not _due(info, record, marks):
            return
        with contextlib.ExitStack() as stack:
            try:
                stack.enter_context(common.file_lock(common.flow_dir(flow) / LOCK,
                                                     wait=busstore.LOCK_WAIT_S))
            except common.LockTimeout:  # another process posts them
                return
            info, record, marks = _read(flow)
            for story, facts in _due(info, record, marks):
                _post(info, record, marks, story, facts)
    except (Exception, SystemExit) as exc:
        with contextlib.suppress(Exception, SystemExit):
            _fault(flow, exc)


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

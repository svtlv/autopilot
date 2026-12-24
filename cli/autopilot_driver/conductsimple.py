"""The passes of the conductor over a SIMPLE flow (Story 15): one story, no epic.

`Conductor.step` calls `conduct` for a SIMPLE flow after its checks of a quiet flow and of a final
record. One pass does one step of the virtual story (`simplestory.SIMPLE_ID`) in `conductor.json`:

    plan ──────────────────────► explain ─► decide ─► run ───────► publish ───────► flow `done`,
      │ a task: the plan session     └── simpledecide ──┘ │             │           record `done`
      │ a given file: no session  ▲                       │ failed      │ refused
      └─► plan check ─────────────┘                       ▼             ▼
             │ not usable                           conductfail   driver question:
             ▼                                                    Stop the flow | Try again
      driver question: Stop the flow | Plan again (a new plan session from the task)

Note: each word of the first line is one stage of the story record. With `decide = 0` the stage
after the plan check is `decide` at once. A conductor that starts again reads the record, the
sessions and the publish of the flow first, so no plan session, run or publish starts twice. The
flow ends at the publish: no CI wait and no merge.

Rules of the plan:
- The plan session follows the rules of an epic story (`conductstory.plan_session`): its prompts
  go to `conductprompt` with the kind `PLAN`, a failed start and a lost session get one driver
  question. It runs in the flow repository with the task of the flow and the runner flags of `flow
  start`, and it has no `step`.
- A plan file that the flow started with (`flow start --plan`) gets the plan check only. `Plan
  again` puts its path into `superseded`, so the next pass plans from the task.
- `check` is the one way into the stages after the plan, also for a revised plan (`simpledecide`).
  Its write drops the question, the places and the open revision of the plan before it, so no old
  answer starts a run.
- `title` and `goal` of the plan go into the story record: the runner can move the plan file before
  the pull request text needs them.

Rules of the run:
- `run` starts `AP run` in this process (`runcmd.start_simple_run`) with the place that the user,
  the timer or `decide = 0` chose and the runner flags of `flow start`. It looks for earlier work
  first: an open new-worktree journal (the same start goes on), the run of the record, and a run
  session of the flow that a kill left with no record (`conductheal.last_run`).
- The watch of the run is the one of an epic story (`conductstory.watch_run`): the prompts, a
  resume, a stopped run (a driver question) and a failed run (`conductfail`: `run-failed`, the limit
  rule).
- The limit rule starts the run again in the folder of the run (`start_again`), never in a second
  worktree.
- A kill can leave a recorded run with no supervisor (`flowreopen` records the new run of an ended
  flow first). Before the conductor finishes such a start, it reads the final request (`unstarted`).
  A merged request: nothing starts, and the flow and the record end (`end_merged`). A request that
  cannot be read: the driver question of a run that did not start.

Rules of the change requests (Story 13, `AP change add`):
- `changeapply.route` runs first in each pass. It puts an open change into the text of a plan
  session that did not start, into the feedback of a draft, or into the batch of a running run.
- At the implement question, `simpledecide` starts the batch. `route` goes on with it, and it owns
  the flow until `changed` checks the new plan. Then the user gets a new explanation and question.
- The end of the flow refuses each change that is still open (`close`).

Rules of the publish:
- A run that ended `done` is published, and then the flow ends. The flow keeps its `publish_choice`.
  A request is not necessary: `AP publish` ends the flow also with a push only, with no `gh`, or with
  no remote.
- `published` in the story record is the guard. A publish that a kill left with no record is found
  in `flow.json` or in the log of the run session (`publish.ended_publish`).
- A publish follows the retry rule (`publishretry`): a temporary error gets new tries. A refused
  publish asks one driver question. With no network it asks nothing (`offline`), and a later
  pass tries again, until `network_wait` is over. Its problem names the run branch (`by_hand`).
- `close` ends the flow after the publish, when no session of it is live. Before that, the request
  gets its draft state and its list of open problems (`settle_request`, `finalpr`). A kill between
  these steps leaves the flow open, and the next pass does the rest with no second publish. A flow
  that the user ended with `AP publish` gets this too, while its record is open (`conductor`).
- A newer run of the flow (the user started it) replaces the published one: back to the stage `run`.

Rules of a flow that nobody can go on with (`given_up`, `end`):
- Each driver question recommends the option that goes on (`conductstory.recommended`). A timer takes
  it one time. After that, or with no option, the flow ends `done`, `incomplete` (`conductgiveup`).
- The failed run is published first (`publish_failed`), as the `publish_choice` says: `pr` gives a
  draft, `push` pushes the branch, `off` publishes nothing. A run that the driver stopped is a failed
  run. A run that the owner stopped gets no publish (`failed_run`).
- This publish says nothing about the end of the flow, so it has its own check (`unpublished`). With
  no try left its problem stays, and the flow ends all the same.
- A flow that has a request, also one of an earlier end, then gets the list of its problems there.
- A run that the owner starts before the end wins: the conductor follows it.

No runner gate: only an epic needs a new runner (`gate.require_epic`).

Layer: it imports `changeapply`, `changeresume`, `changerun`, `changes`, `common`, `conductend`,
`conductfail`, `conductgiveup`, `conductheal`, `conductprompt`, `conductpush`, `conductrec`,
`conductstory`, `control`, `decide`, `finalpr`, `flowdone`, `flowreopen`, `flows`, `guard`, `layout`,
`place`, `publish`, `publishretry`, `questions`, `remotes`, `runcmd`, `simpledecide`, `simpleexplain` and
`simplestory`. Only `conductor` imports it.
"""
import functools
from pathlib import Path

from . import (
    changeapply, changeresume, changerun, changes, common, conductend, conductfail, conductgiveup,
    conductheal, conductprompt, conductpush, conductrec, conductstory, control, decide, finalpr,
    flowdone, flowreopen, flows, guard, layout, publish, publishretry, questions, remotes, runcmd,
    simpledecide, simpleexplain, simplestory)
from .place import implementation_place, run_work
from .simplestory import given_plan, SIMPLE_ID

PLAN_FILE = 'plan-file'  # the driver question of a given plan file that the runner cannot use
PUBLISH = 'publish'      # the driver question of a refused publish
# why: (options, reason, recommended option) of each driver question that only a SIMPLE flow has
ASKS = {PLAN_FILE: ([conductstory.STOP_FLOW, conductstory.PLAN_AGAIN],
                    'the driver never runs a plan that the runner cannot use; `Plan again` starts '
                    'a plan session from the task of the flow', conductstory.ON),
        PUBLISH: ([conductstory.STOP_FLOW, conductstory.TRY_AGAIN],
                  'the publish of the run did not end; the flow decision log has the reason',
                  conductstory.ON),
        **simpledecide.ASKS}
PUBLISHED = 'its run is done and published'  # why the flow is done
NO_REQUEST = f'{PUBLISHED} with no pull request'
CLOSE_WAITS = 'the flow is published: it ends when its live sessions end'
NOT_ENDED = 'the run of the flow did not end'  # why the request of a failed run is a draft

note = conductprompt.note


def conduct(conductor, rec, info):
    """One pass over a SIMPLE flow: None to go on, else the result of the process."""
    flow, before = conductor.flow, rec
    if SIMPLE_ID not in (rec.get('stories') or {}):
        conductrec.update_story(flow, SIMPLE_ID, stage='plan')
    changeapply.route(conductor, conductrec.read(flow), info)  # first: a plan text gets the changes
    rec = conductrec.read(flow) or {}
    story = conductrec.story(rec, SIMPLE_ID)
    conductor.leases.claim(story['stage'])  # each stage of a simple flow is one of `flows.STAGES`
    # a published flow that a kill left open has its end only: no stage starts again
    out = close(conductor) if finished(flow, info) else visit(conductor, story, rec, info)
    if out is not None:
        return out
    conductfail.catch_up(flow, conductrec.read(flow))  # after the visit: the newest run
    fresh = conductrec.read(flow) or {}
    return conductstory.end_pass(conductor, before, fresh,
                                 conductrec.story(fresh, SIMPLE_ID)['stage'])


def finished(flow, info):
    """True when the flow has its end: `flowdone.flow_finished`, and the publish record is of the
    newest run. A run that started after the published one (the user resumed or started it, while
    the flow was open) has a result that no record holds: the stages of the story follow it."""
    if not flowdone.flow_finished(info):
        return False
    saved = info.get('publish') or {}
    if info.get('state') == flows.DONE or not saved.get('session'):
        return True
    return conductfail.newer_run(flow, SIMPLE_ID, saved['session']) is None


def visit(conductor, story, rec, info):
    """One step of the story; None, or the result of the process."""
    flow = conductor.flow
    if decide.flow_quiet(flow):
        return None
    conductprompt.catch_up(flow, rec, kind=conductprompt.PLAN)
    if changeapply.owns(flow, SIMPLE_ID):
        return changed(conductor, story, rec, info)
    if story['ask']:
        if story['ask'].get('why') == PUBLISH:  # `Try again`: before the question clears
            publishretry.renew_on_retry(flow, story['ask'], SIMPLE_ID, story['run_session'])
        return conductstory.wait_ask(conductor, SIMPLE_ID, story, (info.get('plan'),))
    if story['stage'] == 'plan':
        return plan(conductor, story, rec, info)
    if story['stage'] == 'explain':
        return simpledecide.explain(conductor, story, info)
    if story['stage'] == 'decide':
        return simpledecide.follow(conductor, story, info,
                                   functools.partial(check, conductor, info))
    if story['stage'] == 'run':
        return run(conductor, story, rec, info)
    if story['stage'] == 'publish':
        return publish_stage(conductor, story, info)
    return None


# the plan ----------------------------------------------------------------------------------------

def plan(conductor, story, rec, info):
    """The plan of the flow: the file that it started with, or the file of its plan session."""
    given = given_plan(info, story)
    if given:
        rel = layout.repo_relative(info['repo'], given)
        return check(conductor, info, rel,
                     f'the flow started with the plan {rel}: no plan session', PLAN_FILE)
    return conductstory.plan_session(
        conductor, SIMPLE_ID, info['repo'], story, rec, info,
        functools.partial(start_plan, conductor, info), functools.partial(written, conductor, info))


def written(conductor, info, session, st):
    """The plan session is done: the check of the plan file that it names."""
    rel = conductheal.inside(info['repo'], st.get('plan_file'))
    return check(conductor, info, rel, f'the plan session {session} wrote the plan {rel}', 'plan',
                 session)


def start_plan(conductor, info):
    """Start the plan session from the task of the flow, with the changes that the flow has
    (`changeapply.to_story_text`); its id, or None (a driver question)."""
    return conductstory.start_plan(conductor, SIMPLE_ID, info['repo'], info,
                                   desc=info.get('task') or '',
                                   block=changes.story_block(conductor.flow, SIMPLE_ID))


def check(conductor, info, rel, done, why, session=None):
    """The plan file rel (relative to the flow repository, or absolute) must pass `plan check`,
    else the driver question `why` (session: the plan session that it names). A usable plan goes to
    the next stage, and the log gets the line `done`."""
    flow, path = conductor.flow, Path(info['repo']) / rel if rel else None
    verdict = conductstory.plan_verdict(info['repo'], path)
    if verdict not in conductstory.USABLE:
        note(flow, 'the plan of the flow fails plan check', f'plan check: {verdict}')
        return conductstory.ask(conductor, SIMPLE_ID, why, session, {**conductstory.ASKS, **ASKS})
    title, goal = simpleexplain.head_of(path)
    conductrec.update_story(
        flow, SIMPLE_ID, plan_file=rel, title=title, goal=goal,
        stage='decide' if simpledecide.implements_unasked() else 'explain',
        question=None, places=[], place=None, revise=None)  # they were of the plan before this one
    note(flow, done, f'plan check: {verdict}')
    return None


def changed(conductor, story, rec, info):
    """A batch of change requests owns the flow. When it brought them into a plan with no run, the
    plan gets its check, and the batch ends."""
    entry, rel = conductrec.change(rec, SIMPLE_ID), story['plan_file']
    if entry['phase'] != 'committed' or entry['session']:
        return None  # `changeapply.route` goes on with it
    out = check(conductor, info, rel, f'the plan {rel} got its change requests',
                simpledecide.REVISED)
    if out is None:
        changerun.release(conductor.flow, SIMPLE_ID)
    return out


# the run -----------------------------------------------------------------------------------------

def run(conductor, story, rec, info):
    """Find or start the run of the plan, and watch it to its end."""
    flow, first = conductor.flow, story['run_session']
    opened = conductheal.open_worktree_journal(flow, story['plan_file'])
    late = unstarted(flow, first)
    why = flowreopen.final_request(info) if opened or late else None
    if why:
        return not_opened(conductor, late, why)
    if opened or not first:
        found = None if opened else conductheal.last_run(flow, SIMPLE_ID)
        first = adopt(conductor, info, found) if found else start(conductor, story, info)
        if first is None:
            return None  # the driver question waits
        conductrec.update_story(flow, SIMPLE_ID, run_session=first)
    return conductstory.watch_run(conductor, SIMPLE_ID, story, rec, first,
                                  functools.partial(ran, flow),
                                  functools.partial(start_again, conductor, info))


def unstarted(flow, session):
    """The run whose start a kill left open, with no registered supervisor: the newest one of the
    resume chain of session, or the newer run that replaced it after its end (as in
    `conductstory.watch_run`). None when there is none, or when nobody knows its state."""
    newest = session and guard.newest(session)
    st = conductheal.state_of(newest) if newest else {}
    if st.get('pid') and st.get('status') in ('failed', 'stopped'):
        newest = conductfail.newer_run(flow, SIMPLE_ID, newest)
        st = conductheal.state_of(newest) if newest else {}
    return newest if st and not st.get('pid') else None


def not_opened(conductor, session, why):
    """The final request does not let the run session start (`flowreopen.final_request` gives why):
    the end of the flow when it is merged, else the driver question."""
    if why.endswith(flowreopen.MERGED):
        return end_merged(conductor, session, why)
    return not_started(conductor, why)


def end_merged(conductor, session, why):
    """The final request is merged, so the run session (None: it has no folder yet) never starts: the
    flow and the record end. A supervisor that registered first keeps the flow open: the next pass
    follows its run."""
    flow = conductor.flow

    def runs():
        """Under the flow lock: the launch of the user is over. A late supervisor finds the end of
        the session and starts no runner."""
        if session is None:
            return False
        control.end_unregistered(conductprompt.session_folder(session), why)
        return bool(conductheal.state_of(session).get('pid'))
    if session:
        conductrec.update_story(flow, SIMPLE_ID, run_session=session)
    if not flowdone.close_run(flow, f'no run starts: {why}', unless=runs):
        return None
    return close(conductor)


def ran(flow, session):
    conductrec.update_story(flow, SIMPLE_ID, stage='publish')
    note(flow, f'the run {session} of the flow is done: the conductor publishes it',
         'the run session ended done')


def session_meta(session):
    """The session.json of a session, or {}."""
    return common.read_json(conductprompt.session_folder(session) / 'session.json', {}) or {}


def adopt(conductor, info, session):
    """The run session that a kill left with no record: its id, or None when its launch cannot be
    finished (a driver question)."""
    flow = conductor.flow
    problem = conductheal.finish_launch(flow, session_meta(session).get('repo') or info['repo'],
                                        session, info.get('cli_args') or (), 'run')
    if problem:
        return not_started(conductor, problem)
    note(flow, f'the conductor follows the run {session} of the flow',
         'the session started before the conductor wrote its record')
    return session


def start(conductor, story, info):
    """Start the run in the place of the story record: its session id, or None."""
    return launch(conductor, info['repo'], story['plan_file'],
                  (story['place'] or {}).get('run_args') or (), info.get('cli_args') or ())


def start_again(conductor, info, extra):
    """Start the run of the same plan again with more runner flags (extra), in the folder of the
    run: its worktree, or the flow repository. A run that made its branch is on it, so `AP place`
    gives the arguments that fit now."""
    folder, plan = simplestory.worktree_of(info, SIMPLE_ID), simplestory.plan_path(info)
    if plan is None:
        return not_started(conductor, 'the plan file of the run is gone')
    here = next(option for option in implementation_place(folder, plan=plan)['options']
                if option['option'] == 'here')
    flags = [arg for arg in info.get('cli_args') or () if arg != '--worktree']
    return launch(conductor, folder, layout.repo_relative(folder, str(plan)), here['run_args'],
                  runcmd.with_flags(flags, extra))


def launch(conductor, folder, rel, run_args, cli_args):
    """`AP run` of the plan rel in the folder: the session id, or None when it did not start (one
    driver question then)."""
    flow = conductor.flow
    try:
        with decide.in_folder(folder):
            started = runcmd.start_simple_run(flow, rel, run_args, cli_args)
    except conductheal.FAILED_STARTS as exc:
        return not_started(conductor, conductprompt.problem_of(exc, ''))
    note(flow, f"the conductor started the run {started['session']} of the flow",
         f'the plan {rel}' + (' (resumed)' if started.get('resumed') else ''))
    return started['session']


def not_started(conductor, problem):
    """The run did not start: the driver question waits."""
    note(conductor.flow, 'the conductor could not start the run of the flow', problem)
    conductstory.ask(conductor, SIMPLE_ID, 'run-start')
    return None


# the publish and the end of the flow -------------------------------------------------------------

def publish_stage(conductor, story, info):
    """Publish the done run once, then end the flow."""
    flow, session = conductor.flow, story['run_session']
    newer = conductfail.newer_run(flow, SIMPLE_ID, session)
    if newer:
        late = unstarted(flow, newer)
        why = flowreopen.final_request(info) if late else None
        if why:
            return not_opened(conductor, late, why)
        if not conductheal.launched(flow, newer):  # a kill can leave the start of the run open
            note(flow, f'the conductor could not finish the start of the run {newer}',
                 'the run of the flow stays as it is')
            return conductstory.ask(conductor, SIMPLE_ID, 'run-start')
        conductrec.update_story(flow, SIMPLE_ID, stage='run', run_session=newer, published=None)
        note(flow, f'the conductor follows the run {newer} of the flow',
             f'it started after the run {session}')
        return None
    if not story['published']:
        if not conductend.enabled():
            return None  # test only: `AUTOPILOT_END_STAGES=off`
        given = earlier_publish(info, session)
        if given is None:
            got = publishretry.attempt(
                flow, SIMPLE_ID, session, functools.partial(publish_run, flow, story, info),
                functools.partial(offline, flow, session),
                'the pull request of the flow', by_hand=functools.partial(by_hand, session))
            if got.kind == publishretry.WAIT:
                return None
            if got.kind == publishretry.SPENT:
                return refused(conductor, session, got.problem)
            given = result_of(got.out)
        publishretry.solve(flow, SIMPLE_ID)  # also after a publish by hand
        save_published(flow, session, given)
    return close(conductor)


def result_of(out):
    """What the story record keeps of the result of `AP publish`."""
    return {'pr': (out['pr'] or {}).get('url'), 'pushed': out['pushed'], 'skipped': out['skipped']}


def save_published(flow, session, given):
    conductpush.went_through(flow, SIMPLE_ID)  # before the mark: a kill repeats it
    conductrec.update_story(flow, SIMPLE_ID, published=given)
    note(flow, f'the publish of the run {session} of the flow ended',
         given['pr'] or given['skipped'] or 'the branch is pushed, with no pull request')


def earlier_publish(info, session):
    """What a publish of the run session gave before a kill, or by the hand of the user; None when
    none ended."""
    saved = info.get('publish') or {}
    if saved.get('session') == session and flowdone.publish_done(saved):
        return {'pr': saved.get('pr'), 'pushed': True, 'skipped': None}
    return publish.ended_publish(conductprompt.session_folder(session))


def publish_run(flow, story, info, failed=False):
    """`AP publish` of the run in its folder, with the built-in text: (its result, None), or (its
    result, the problem). failed: the run did not end `done`, so a new request is a draft."""
    out, problem = conductpush.publish_story(
        flow, None, story['run_session'], simplestory.worktree_of(info, SIMPLE_ID),
        title=story['title'], body_file=simpleexplain.pr_body(flow, info),
        draft=NOT_ENDED if failed else None)
    # the user must repeat a publish of a done run that did not end the flow
    if problem is None and (unpublished(out) if failed else 'flow_done' not in out):
        problem = common.one_line(out.get('skipped')) or 'the publish did not end'
    return out, problem


def unpublished(out):
    """True when the publish of a failed run did not do what the choice of the flow (`mode` of its
    result) says: `pr` needs the URL of the request, `push` needs the pushed branch. A run with no
    commit of its own (also one with no branch) has nothing to publish."""
    if out['mode'] == 'off' or out.get('commits', 0) == 0:
        return False
    return not (out['pushed'] if out['mode'] == 'push' else (out['pr'] or {}).get('url'))


def by_hand(session):
    """The action of the owner for a publish with no try left, also after the end of the flow: the
    command, then the branch that has the work (a long name is cut at the end)."""
    meta, command = session_meta(session), f'correct the cause, then AP publish {session}'
    return f'{command}; the work is on the branch {run_work(meta)[0]}' if meta else command


def refused(conductor, session, problem):
    """A refused publish: its problem goes to the flow log, and the driver question waits. With no
    network there is no question, and the next pass tries again."""
    flow = conductor.flow
    if decide.flow_quiet(flow) or offline(flow, session, problem):
        return None  # a stop came: the next pass ends the conductor
    note(flow, f'the conductor could not publish the run {session} of the flow', problem)
    return conductstory.ask(conductor, SIMPLE_ID, PUBLISH, session, asks=ASKS)


def offline(flow, session, problem):
    """`conductpush.no_network` for the publish of the run session to the remote of the run folder.
    The branch is the base of the pull request: the remote has no run branch before the first
    publish."""
    now = simplestory.view(flows.load_flow(flow) or {})
    folder, meta = now['worktree'], session_meta(now['session'])
    return bool(meta) and conductpush.no_network(
        flow, (folder, *remotes.git_remote(folder)), run_work(meta)[2],
        'publish', f'publish of the run {session}', problem, SIMPLE_ID, f'AP publish {session}')


def run_after(flow, info):
    """True when a run started after the published one (the run of the story record, or the one of
    the publish record when the user published a newer run): it can have no supervisor yet, so it
    is no live session. The next pass follows it."""
    known = [s for s in (conductrec.story(conductrec.read(flow), SIMPLE_ID)['run_session'],
                         (info.get('publish') or {}).get('session')) if s]
    return bool(known) and all(conductfail.newer_run(flow, SIMPLE_ID, s) for s in known)


def settle_request(flow, published=None):
    """The request of the flow gets the problems that the end of the flow leaves open: a draft with
    their list, or a ready one with no list (`finalpr.apply`). published: see
    `flowdone.open_problems`. True when that ended, also with no request; False: a later pass tries it
    again."""
    info = flows.load_flow(flow) or {}
    left, saved = flowdone.open_problems(info, published), info.get('publish') or {}
    if not saved.get('pr') or not conductend.enabled():
        return True
    # the reasons of a run that did not end are over with its problems
    return finalpr.apply(flow, saved['pr'], left,
                         keep_draft=bool(saved.get('done') and saved.get('draft')))


def close(conductor):
    """End the published flow, then the record: the result `done`. None while a session of the flow
    lives, or its request waits for a write: the next pass tries again."""
    flow = conductor.flow
    info = flows.load_flow(flow) or {}
    is_open = info.get('state') != flows.DONE  # else `AP publish` of the user ended it
    if is_open:
        live = flowdone.live_sessions(flow)
        if live:  # no write of flow.json in each pass
            simpledecide.note_once(flow, CLOSE_WAITS, f"live sessions: {', '.join(live)}")
            return None
        if run_after(flow, info):
            return None  # its result decides about the request
    why = PUBLISHED if info.get('publish') else NO_REQUEST
    if not settle_request(flow, why if is_open else None):
        return None
    if is_open and not flowdone.close_run(flow, why, unless=lambda: run_after(flow, info)):
        return None  # a session, a newer run or a stop came between
    # a change request that came in this pass gets its refusal: no later pass does it
    changeapply.route(conductor, conductrec.read(flow), flows.load_flow(flow))
    questions.cancel(flow)  # nobody acts on an answer now
    if not flowdone.end_record(flow):
        return None  # a run opened the flow again: the next pass follows it
    conductor.leases.end_all()
    conductor.leases.release()
    return conductor.result('done')


# the end of a flow that nobody can go on with ----------------------------------------------------

def end(conductor, rec, info):
    """One pass of the end of a SIMPLE flow (`conductgiveup.end`), with its `last_writes`. The end can
    wait for a publish. A run that the owner started since then carries the work on, so the
    conductor follows it: the end would stop it."""
    flow, story = conductor.flow, conductrec.story(rec, SIMPLE_ID)
    session = story['run_session']
    newer = conductfail.newer_run(flow, SIMPLE_ID, session) if session else None
    if newer and conductheal.state_of(newer).get('pid'):  # else its start failed: no work goes on
        with conductrec.edit(flow) as saved:
            saved['given_up'] = None
            conductrec.answered(saved, SIMPLE_ID, None, 'user')  # as `flowreopen`: no mark of a timer
            saved['stories'][SIMPLE_ID] = dict(conductrec.story(saved, SIMPLE_ID), stage='run',
                                               run_session=newer, ask=None, published=None)
        note(flow, f'the conductor follows the run {newer} of the flow',
             f'it started after the run {session}, so the flow does not end now')
        return None
    return conductgiveup.end(conductor, rec['given_up'],
                             functools.partial(last_writes, flow, story, info))


def last_writes(flow, story, info):
    """The publish of the failed run, then the state of the request of the flow. True when both ended;
    False: a later pass tries again."""
    return publish_failed(flow, story, info) and settle_request(flow)


def failed_run(story):
    """The run whose work the end of the flow publishes, or None: the flow has no run, its run is done
    (its publish has its own stage), or the owner stopped it. The driver stops a run in two cases: at a
    prompt with no safe answer (the question of the story record says so), and for a batch of change
    requests (`stopped_after`), whose resume can fail."""
    session = story['run_session']
    st = conductheal.state_of(session) if session else {}
    if st.get('status') == 'stopped':
        by_batch = st.get('stopped_after') and not changeresume.user_stopped(session)
        return session if by_batch or (story['ask'] or {}).get('why') == conductstory.RUN_PROMPT \
            else None
    return session if st.get('status') == 'failed' else None


def publish_failed(flow, story, info):
    """Publish the failed run of the flow once, as its `publish_choice` says. True when that ended, also
    with nothing to publish or with no try left (its problem then stays); False: a later pass tries it
    again."""
    session = failed_run(story)
    if session is None or story['published'] or not conductend.enabled():
        return True
    got = publishretry.attempt(
        flow, SIMPLE_ID, session, functools.partial(publish_run, flow, story, info, failed=True),
        functools.partial(offline, flow, session), 'the publish of the failed run',
        by_hand=functools.partial(by_hand, session))
    if got.kind == publishretry.WAIT:
        return False
    if got.kind == publishretry.DONE:
        save_published(flow, session, result_of(got.out))
    else:
        note(flow, f'the conductor could not publish the failed run {session} of the flow',
             got.problem)
    return True

"""The end of a SIMPLE flow that nobody can go on with, and of one with no conductor (Story 8 of the
retry epic).

    the field `given_up` of conductor.json
        ├─ of the conductor (`conductgiveup.give_up`) ──► `last_writes`: a failed run is published
        └─ of the end pass (`endpass.begin`) ───────────► `lost_writes`: the newest run is published,
                                                          also a done one
    then: the list of problems in the request ──► the flow is `done`, `incomplete`

Note: `conductgiveup.end` stops the live sessions first and closes the flow last. It makes the writes
between the two again after a kill, and the publish comes one time.

Rules:
- Each driver question recommends the option that goes on (`conductstory.recommended`). A timer takes
  it one time. After that, or with no option, the flow ends `done`, `incomplete` (`conductgiveup`).
- The failed run is published first (`publish_failed`), as the `publish_choice` says: `pr` gives a
  draft, `push` pushes the branch, `off` publishes nothing. A run that the driver stopped is a failed
  run. A run that the owner stopped gets no publish (`failed_run`).
- This publish says nothing about the end of the flow, so it has its own check (`unpublished`). With
  no try left its problem stays, and the flow ends all the same.
- A flow that has a request, also one of an earlier end, then gets the list of its problems there.
- A run that the owner starts before the end wins: the conductor follows it.
- The end pass (`endpass`) has no conductor that can follow a run. It publishes the newest run of the flow
  (`lost_run`), also a done one, and one that it stopped itself. It reads who stopped the run before it
  stops a session.

Layer: it imports `changeresume`, `common`, `conductend`, `conductfail`, `conductgiveup`, `conductheal`,
`conductrec`, `conductsimple`, `conductstory`, `endpass`, `flowend`, `flows`, `guard`, `publishretry`,
`reportmodel` and `simplestory`. Only `conductor` imports it.
"""
import functools

from . import (
    changeresume, common, conductend, conductfail, conductgiveup, conductheal, conductrec,
    conductsimple, conductstory, endpass, flowend, flows, guard, publishretry, reportmodel)
from .simplestory import SIMPLE_ID

note = conductsimple.note


def end(conductor, rec, info):
    """One pass of the end of a SIMPLE flow (`conductgiveup.end`), with its `last_writes`. The end can
    wait for a publish. A run that the owner started since then carries the work on, so the
    conductor follows it: the end would stop it. In the end pass no conductor follows it."""
    flow, story = conductor.flow, conductrec.story(rec, SIMPLE_ID)

    def finish(given, writes):
        return conductgiveup.end(conductor, given,
                                 functools.partial(reportmodel.around, flow, writes))
    if endpass.is_lost(rec['given_up']):
        given = lost_run(flow, story, rec['given_up'])
        return finish(given, functools.partial(lost_writes, flow, given['run']))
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
    return finish(rec['given_up'], functools.partial(last_writes, flow, story, info))


def last_writes(flow, story, info):
    """The publish of the failed run, then the state of the request of the flow. True when both ended;
    False: a later pass tries again."""
    return publish_failed(flow, story, info) and flowend.settle(flow)


def lost_run(flow, story, given):
    """The field given of the end pass with `run`: the newest run of the flow, also one that the conductor
    did not record, or None: no run, or the owner stopped it. The record gets it before a session stops,
    so a stop by the end pass is no stop of the owner."""
    if 'run' in given:
        return given
    session = conductheal.last_run(flow, SIMPLE_ID)
    stopped = session and conductheal.state_of(session).get('status') == 'stopped'
    given = {**given, 'run': failed_run(dict(story, run_session=session)) if stopped else session}
    with conductrec.edit(flow) as rec:
        if endpass.is_lost(rec.get('given_up')):  # else the owner took the flow back
            rec['given_up'] = given
            if session and session != story['run_session']:
                rec['stories'][SIMPLE_ID] = dict(conductrec.story(rec, SIMPLE_ID), published=None,
                                                 run_session=session)
    common.crash_point('endpass.run')
    return given


def lost_writes(flow, run):
    """`last_writes` of the end pass for the run of `lost_run`, which ended or was stopped now."""
    info = flows.load_flow(flow) or {}
    story, done = conductrec.story(conductrec.read(flow), SIMPLE_ID), False
    if run:
        story['run_session'] = guard.newest(run)  # the watchdog can have resumed it before the stop
        done = conductheal.state_of(story['run_session']).get('status') == 'done'
        earlier = conductsimple.earlier_publish(info, story['run_session']) if done else None
        if earlier and not story['published']:
            conductsimple.save_published(flow, story['run_session'], earlier)
        elif not publish_last(flow, story, info, failed=not done):
            return False
        done = done and bool(conductrec.story(conductrec.read(flow), SIMPLE_ID)['published'])
    return flowend.settle(flow, published=conductsimple.PUBLISHED if done else None)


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
    return failed_run(story) is None or publish_last(flow, story, info, failed=True)


def publish_last(flow, story, info, failed):
    """The publish of the run of the story record at the end of the flow, once. failed: it did not end
    `done`. The result is the one of `publish_failed`."""
    session = story['run_session']
    if story['published'] or not conductend.enabled():
        return True
    got = publishretry.attempt(
        flow, SIMPLE_ID, session,
        functools.partial(conductsimple.publish_run, flow, story, info, failed=failed),
        functools.partial(conductsimple.offline, flow, session), 'the publish of the run',
        by_hand=functools.partial(conductsimple.by_hand, session))
    if got.kind == publishretry.WAIT:
        return False
    if got.kind == publishretry.DONE:
        conductsimple.save_published(flow, session, conductsimple.result_of(got.out))
    else:
        note(flow, f'the conductor could not publish the {"failed " if failed else ""}run {session} '
                   'of the flow', got.problem)
    return True

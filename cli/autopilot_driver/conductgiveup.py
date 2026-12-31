"""The end of a part that nobody can go on with (Story 8 of the retry epic): no reply came, or the
one try of a timer did not help.

A story of `steps` is blocked, and the other stories go on (`conductstop.block`). Each other subject
has no other story: the design stage, the SIMPLE story and the epic step. Its end is the end of the
flow, with the result `incomplete`:

    a question ends with no answer, a timer takes a stop answer, or a
    failure comes again after the timer took the recommended option
          │
          ▼
    give_up ──► the field `given_up` of `conductor.json`, one write (or `endpass.begin`, for a flow
          │     whose conductor the watchdog gave up)
          ▼  each pass of the conductor, before each other step
    end ──► 1  one problem, when no other open one says why
            2  the live sessions of the flow stop. A report model goes on: only the end pass stops it
            3  the last writes on the host: the publish of the failed run of a SIMPLE flow
               (`simpleend.last_writes`), or the final request from the pushed commits when a
               story is merged (`flowend.last_writes`). Then its draft state and its list of
               problems
            4  flow.json `done`, `incomplete`; the record `done`

Note: `give_up` changes only the record, so its caller can drop the result. After a kill, or while a
session cannot be stopped or a publish waits for its next try, the next pass does each step again,
and nothing comes twice.

Rules:
- It keeps each branch, worktree and commit, and it merges nothing.
- Only an answer of the owner, or `flow stop`, stops a flow (`conductstop.stop_story`). A stop answer
  of the user counts before the writes on the host and before the close (`endpass.stop_answer`), also
  for a question that the dead conductor asked: then `conductor.stop`, and no write on the host.
- A given action (`resume_action`, `prompt_action`) always gets its problem, also beside an open one:
  only this problem names the command or the prompt that the owner needs.
- A requeue that comes before the end clears `given_up` (`flowreopen`): the flow stays open. So `end`
  reads the field again under the flow lock.
- The texts hold ids and fixed words. Only the action of a prompt holds its text, as one line that
  `retry.clean` cut and scrubbed.

Layer: it imports `common`, `conductanswer`, `conductheal`, `conductprompt`, `conductrec`,
`decidelaunch`, `endpass`, `epicstory`, `flowdone`, `flows`, `guard`, `questions`, `retry`,
`sessionstop` and `simplestory`.
`conductstop`, `conductstory`, `simpleend`, `conductepicask`, `flowend` and `conductor` import it.
"""
from . import (
    common, conductanswer, conductheal, conductprompt, conductrec, decidelaunch, endpass, epicstory,
    flowdone, flows, guard, questions, retry, sessionstop, simplestory)

PROBLEM = 'question'  # the class of the problem that `end` writes
PUBLISH = 'publish'  # the class of a refused publish (`publishretry.STEP`), its cause is the run
AGAIN = 'a timer took the recommended option one time, and it failed again'


# the action of the owner -----------------------------------------------------------------------

def next_command(flow, sid):
    """What the owner does after the cause is corrected, for the story sid (None: the design
    stage)."""
    if conductanswer.blockable(flow, sid):
        return flows.requeue_command(flow, sid)
    if sid is not None and epicstory.is_epic(sid):
        return f'AP design publish --flow {flow}'
    return endpass.run_command(run_of(flow, sid))


def run_of(flow, sid):
    """The recorded run of the SIMPLE story sid, or None."""
    return conductrec.story(conductrec.read(flow), sid)['run_session'] if sid else None


def resume_action(flow, sid, session):
    """The action for a run that only the owner resumes. A blocked story stays blocked during the
    resume, so it is queued again after it."""
    resume = f'AP resume {session}'
    return f'{resume}, and when the run is done: {next_command(flow, sid)}' \
        if conductanswer.blockable(flow, sid) else resume


def prompt_action(flow, sid, prompt):
    """The action for a prompt of the runner that has no safe answer. The command comes first: the
    problem cuts a long text at its end."""
    return f'{next_command(flow, sid)}. The runner asked: {retry.clean(prompt)}'


# the end ---------------------------------------------------------------------------------------

def give_up(conductor, sid, reason, cause=None, action=None):
    """Nobody can go on with the subject sid (None: the design stage), which is no story of `steps`:
    keep that in the record. reason: why; cause: the question id, or the `why` of the question that is
    not asked again; action: the action of the owner, when the subject has its own one. None: the
    caller goes on, and the next pass runs `end`."""
    flow = conductor.flow
    with conductrec.edit(flow) as rec:
        if rec.get('given_up'):
            return None
        rec['given_up'] = {'subject': conductrec.subject_of(sid), 'reason': reason, 'cause': cause,
                           'action': action}
    conductprompt.note(flow, f'the conductor ends {simplestory.name_of(sid)} with no result', reason)
    return None


def write_problem(flow, sid, given):
    """The one problem of the subject. None is written when another problem says why it ended
    (`says_why`), unless the owner has an action of its own here. The one of an earlier end of the
    flow goes: its reason and its command can name an older run."""
    subject = given['subject']
    what = f'{simplestory.name_of(sid)} ended with no result: {given["reason"]}'
    action = given['action'] or \
        f'read the flow decision log, correct the cause, then: {next_command(flow, sid)}'
    since = (flows.load_flow(flow) or {}).get('done_at') or 0  # the last end
    others = {}
    for pid, found in retry.problems(flow).items():
        if (found['subject'], found['state']) != (subject, retry.OPEN):
            continue
        if found['class'] != PROBLEM:
            others[pid] = found
        elif (found['what'], found['action']) != (
                retry.clean(what), retry.clean(action, retry.ACTION_CHARS)):
            retry.solved(flow, pid, 'a later end of the flow replaces it')
    why = {pid: found for pid, found in others.items()
           if found.get('at', 0) >= since and says_why(flow, sid, found)}
    if not given['action'] and why:
        for pid, found in why.items():
            if not found['action']:  # such as a decision with no result: the owner needs a command
                retry.act(flow, pid, action)
        return
    retry.problem(flow, PROBLEM, subject, given['cause'] or 'decision', what,
                  skipped='the rest of the flow', action=action)


def says_why(flow, sid, found):
    """True when the open problem found of the subject says why it ends. These say nothing about it: a
    wanted plan change (`flowdone.CHANGE`), the text of the final request, a lost network, which the
    last writes can solve, and the publish of an older run of a SIMPLE flow, which the publish of the
    newest one solves."""
    if found['class'] == flowdone.CHANGE or flowdone.about_request(found) \
            or found['cause'] in retry.NETWORK_CAUSES:
        return False
    return not (found['class'] == PUBLISH and sid == simplestory.SIMPLE_ID
                and found['cause'] != run_of(flow, sid))


def stop_sessions(flow, sid, why):
    """True when no session of the flow runs that this end stops. A session whose state is lost and
    that has no live process does not count. A report model writes the explanation of this end, so it
    goes on. In the end pass (`refused`) nobody takes its text, also when the conductor began the end:
    then it stops too."""
    every = endpass.is_refused(conductrec.read(flow) or {})
    found = flows.flow_sessions(flow)  # first: it restores the session files that are missing
    metas = guard.session_metas()
    left = []
    for session in dict.fromkeys(guard.newest(s['session'], metas) for s in found
                                 if every or not decidelaunch.is_report(s['kind'])):
        st = sessionstop.state_of(session)
        if st and sessionstop.may_hold(st) and not conductheal.stop_old(flow, sid, session, why):
            left.append(session)
    return not left


def end(conductor, given, publish=None):
    """One pass of the end of the subject given (the field `given_up`): the result `done`, or None
    while a session cannot be stopped, or when the flow has work again. publish(): the writes on the
    host for the work that is there, after its sessions stopped; False: a later pass tries them again.
    A stop answer of the user gives the result of `conductor.stop` instead."""
    flow, name = conductor.flow, given['subject']
    sid = None if name == conductrec.DESIGN else name
    lost = endpass.is_lost(given)
    if not lost:  # the lost conductor has its problem (`conductrec.count_restart`)
        write_problem(flow, sid, given)
    common.crash_point('giveup.problem')
    why = endpass.WHY if lost else f'{simplestory.name_of(sid)} ended with no result'
    if not stop_sessions(flow, sid, why):
        return None
    common.crash_point('giveup.stopped')
    stopped = endpass.stop_answer(flow)  # before the writes on the host
    if stopped:
        return conductor.stop(stopped)
    if publish and not publish():
        return None
    common.crash_point('giveup.published')
    stopped = endpass.stop_answer(flow)  # an answer can come during the writes
    if stopped:
        return conductor.stop(stopped)
    with flows.edit_flow(flow) as info:
        if (conductrec.read(flow) or {}).get('given_up') != given:
            return None  # a requeue came first
        if flowdone.close(info, why):
            return None  # a new session or a stop came between
    common.crash_point('giveup.closed')
    conductor.end_changes()
    questions.cancel(flow)  # nobody acts on an answer now
    if not flowdone.end_record(flow):
        return None  # a launch opened the flow again
    conductor.leases.end_all()
    conductor.leases.release()
    return conductor.result('done')

"""The context of a question for the owner: what happened, why the question comes now, the effect of each
answer and the effect of no reply.

The owner decides from the question text alone, so each question has the field `context`:

    happened    what happened, in one or two sentences
    now         why the driver asks now
    effects     one text for each option, or one text for a question with no options
    no_reply    what the driver does when no answer comes
    error       the last error as one line, or None
    step        what the owner does, for a `blocked` item of `flow recover` only

    a caller of the conductor ──► `driver_question` ──► `of_driver` (its `why`, story and session)
    a decision that gave up ────► `decideask` ────────► `of_decision` (its record)
    the plan, a login, a step
    of the owner ───────────────► its caller ─────────► `implement`, `change_text`, `login`, `blocked`
    each other question ────────► `questions.add` ────► `of_question`: the start question, the triage, a
                                                        prompt of a session, a decision model

Note: each line is one way to the same field. `qshow.plain_form` prints it.

Rules:
- The texts are fixed words with ids and commands. Each `why` of the tables `ASKS` and `EPIC_ASKS` has
  its own text here (`DESIGN`, `STORY`, `EPIC`): a new `why` needs a new one. The layout tests check it.
- The effect of a stop answer is the effect of an answer of the owner: the whole flow stops. A timer that
  takes this answer blocks one story only, and `no_reply` says that.
- Two texts are not fixed: `error`, an error of a tool or of the runner, and `step`, the step of a
  `blocked` item. They are data, not an instruction. `error_line` takes out the secrets and the local
  paths, and cuts them.
- The text of a session prompt has no session id: a resumed session keeps the question.

Layer: it imports `common`, `decidebudget`, `decidestore`, `epicstory`, `events`, `flows`, `ini`,
`localpath`, `qshow`, `retry` and `simplestory`, and no module of the conductor: those import
`questions`, which imports this one.
"""
from typing import NamedTuple

from . import common, decidebudget, decidestore, epicstory, flows, ini, localpath, retry, simplestory
from .events import DESIGN_MODES
from .qshow import WAITS

ERROR_CHARS = 300  # the characters of the last error
STEP_CHARS = 1000  # the characters of the step of a `blocked` item; the details file has all of it
MODEL = 'decision-'  # the start of the sender of a question of a decision model, before its ref
# the options that stop: `Stop the story` is the one of a decision
STOPS = ('stop the story', 'stop the flow')
STOP_FLOW, TRY_AGAIN, PLAN_AGAIN = 'Stop the flow', 'Try again', 'Plan again'
RESUMED = 'I resumed the run'
# the answers to `blocked`: `Go on` replaces `Done` when a yes is the whole step
DONE, GO_ON, NOT_NOW = 'Done: I did the step', 'Go on with this work', 'Not now: leave it as it is'

STOPS_ALL = ('The whole flow stops, and the work that exists stays. To continue later, run `AP flow '
             'resume --flow {flow}`.')
ALSO_OTHERS = ' Your answer stops the other stories too.'
# no reply (`WAITS` of `qshow`: the question has no end)
BLOCKS = ('The driver blocks {name} only, and the stories that depend on it wait. The other stories go '
          'on. To queue it again later, run `{command}`.')
ENDS = ('The question ends. The driver records a problem with your action, and the flow ends with the '
        'result `incomplete`.')
TAKES = 'The driver takes the answer `{answer}` for you'
ONE_TIME = (', one time. When the same step fails again, the flow ends with the result `incomplete`, and '
            'the report names your action.')


class Text(NamedTuple):
    """The fixed texts of one `why`. effects: {option: its effect}, with no stop answer (`STOPS_ALL`)."""
    happened: str
    now: str
    effects: dict


DESIGN = {  # the design stage (`conductor.ASKS`)
    'start': Text(
        'The driver could not start the design session of the flow.',
        'The flow has no epic yet, so no story can start.',
        {TRY_AGAIN: 'The driver starts the design session again.'}),
    'design-start': Text(
        'You accepted the epic, but the driver could not prepare its stories (`design start`).',
        'No story starts before this step works.',
        {TRY_AGAIN: 'The driver runs `design start` again. The epic stays as you accepted it.'}),
    'recovery': Text(
        'The design session ended, and it left no epic file that the driver can check.',
        'The driver never guesses which file is the epic, so the design stage cannot go on.',
        {'Start the design again': 'A new design session starts from the task of the flow. It does not '
                                   'use the text of the old session.'}),
}
STORY = {  # a story of an epic, and the one story of a SIMPLE flow
    'worktree': Text(
        'The driver could not open the worktree of {name}. This is the folder where its work is done.',
        'The work of {name} needs this folder, so it cannot go on.',
        {TRY_AGAIN: 'The driver opens the worktree again. Correct the cause first, else it fails again.'}),
    'branch-gone': Text(
        'The worktree of {name} is gone, and its branch is gone too.',
        'The driver can make the folder again only from this branch, and only you know where its commits '
        'are.',
        {TRY_AGAIN: 'The driver makes the worktree again from the branch. Restore the branch first, else '
                    'it fails again.'}),
    'plan-start': Text(
        'The driver could not start the plan session of {name}.',
        'There is no plan yet, so nobody writes code for {name}.',
        {TRY_AGAIN: 'The driver starts the plan session again.'}),
    'plan': Text(
        'The plan session of {name} ended, and it left no plan that the runner can use.',
        'A run needs a plan that passes the plan check. The driver never guesses one.',
        {PLAN_AGAIN: 'A new plan session starts from the beginning. It does not use the old plan.'}),
    'plan-file': Text(
        'The flow started with a plan file, and this file did not pass the plan check.',
        'The driver never runs a plan that the runner cannot use.',
        {PLAN_AGAIN: 'A new plan session writes a plan from the task of the flow. Your file stays as it '
                     'is, and the flow does not use it.'}),
    'plan-revise': Text(
        'The plan was changed as you asked, and the new plan did not pass the plan check.',
        'No run can start with the changed plan.',
        {PLAN_AGAIN: 'A new plan session writes a plan from the task of the flow. It does not use the '
                     'changed plan.'}),
    'no-place': Text(
        'The plan is ready, but the checkout of the flow has no place where a run can work now.',
        'The run needs a free branch or a worktree before it can start.',
        {TRY_AGAIN: 'The driver looks for a place again. Correct the cause first, for example commit your '
                    'open files.'}),
    'run-start': Text(
        'The plan of {name} is ready, but the driver could not start or continue its run.',
        'The code of {name} does not change before the run starts.',
        {TRY_AGAIN: 'The driver starts the run again. The finished tasks stay.'}),
    'run-failed': Text(
        'The run {session} of {name} failed. A decision model looked at it, and the run did not come '
        'back.',
        'The driver has no attempt left to correct this failure without you.',
        {TRY_AGAIN: 'One more decision model looks at the failed run. It resumes the run, or it asks you '
                    'one question.'}),
    'run-budget': Text(
        'The run {session} of {name} failed, and the decision starts of {name} are all used '
        '(`story_decision_starts`).',
        'The driver starts no more model for {name}, so only you can continue the run.',
        {RESUMED: 'The driver follows the new run. Run `AP resume {session}` first, else this question '
                  'comes again.'}),
    'run-stopped': Text(
        'The run {session} of {name} was stopped.',
        'A stop is a choice of the owner, so the driver never starts a stopped run again.',
        {RESUMED: 'The driver goes on with the new run. Run `AP resume {session}` first, else this '
                  'question comes again.',
         'Keep the flow paused': 'The whole flow pauses, and nothing new starts. To go on later, run `AP '
                                 'flow resume --flow {flow}`.'}),
    'publish': Text(
        'The run of {name} is done, but the driver could not publish its work (the push or the pull '
        'request).',
        'Nobody can review or merge the work before it is published. It is safe on its branch.',
        {TRY_AGAIN: 'The driver publishes the same work again, with new tries.'}),
    'merge': Text(
        'The driver could not merge the work of {name} into the branch of the epic.',
        'The epic does not have this work before the merge.',
        {TRY_AGAIN: 'The driver tries the merge again.'}),
    'ci-failed': Text(
        'The checks of the pull request of {name} failed, and the fix attempts of the driver are used.',
        'The driver never merges a story with failed checks.',
        {TRY_AGAIN: 'The driver reads the checks again, also of a commit that you pushed. When they still '
                    'fail, new fix attempts start.'}),
    'merge-conflict': Text(
        'The merge of {name} into the branch of the epic has a conflict, and the fix attempts of the '
        'driver are used.',
        'The driver never takes one side of a conflict with no check, so the merge waits.',
        {TRY_AGAIN: 'A decision model tries again to solve the conflict, with new fix attempts.'}),
}
EPIC = {  # the epic step (`conductasks.EPIC_ASKS`), and the two other texts of `epic-user`
    'epic-publish': Text(
        'The driver could not bring the epic to its host: the merge of the base branch, the push or the '
        'final pull request was refused.',
        'The flow cannot end as complete before this step works.',
        {TRY_AGAIN: 'The driver does the refused step again, with new tries.'}),
    'epic-no-pr': Text(
        'The branch of the epic is pushed, but it has no pull request.',
        'The flow ends with a final pull request, or with your agreement to have none.',
        {'Finish with no pull request': 'The flow ends now. The pushed branch stays, and you open the '
                                        'pull request yourself.',
         TRY_AGAIN: 'The driver tries again to open the pull request.'}),
    'ci-failed': Text(
        'The checks of the final pull request failed, and the fix attempts of the driver are used.',
        'The flow is complete only when these checks pass.',
        {TRY_AGAIN: 'The driver reads the checks again, also of a commit that you pushed. When they still '
                    'fail, new fix attempts start.'}),
    'merge-conflict': Text(
        'The final pull request has a conflict with its base branch, and the fix attempts of the driver '
        'are used.',
        'Nobody can merge the request before the conflict is solved.',
        {TRY_AGAIN: 'A decision model tries again to solve the conflict, with new fix attempts.'}),
    'epic-user': Text(
        'The final pull request waits for a step that only you can do: a login, a network, a check that '
        'cannot run, or a closed request.',
        'The driver has no step of its own left for this request.',
        {TRY_AGAIN: 'The driver reads the request and its checks again. Do your step first.'}),
    'unproved': Text(
        'The driver cannot prove that the final pull request holds the checked work of the epic.',
        'The flow is complete only with this proof.',
        {TRY_AGAIN: 'The driver reads the request again. Correct the request on the host first.'}),
    'merged-parts': Text(
        'The final pull request is merged, but a part of the epic is not in it.',
        'The flow is complete only when the base branch gets each part.',
        {TRY_AGAIN: 'The driver looks for a newer pull request with the missing part. Open it first: the '
                    'question names the command.'}),
}
EVENTS = {  # what happened before a decision model started, for each event of `decidejob.EVENTS`
    'design-prompt': 'The design session asked a question.',
    'design-format': 'The epic did not pass the design check.',
    'plan-prompt': 'The plan session of {name} asked a question.',
    'review-choice': 'The plan review of {name} needs a choice.',
    'run-failed': 'The run of {name} failed.',
    'ci-failed': 'The checks of the pull request of {name} failed.',
    'merge-conflict': 'The merge of {name} has a conflict.',
    'plan-change': 'You asked for a change of the plan of {name}.',
}
UNKNOWN_EVENT = 'A step of the flow needs a decision.'
DROP = 'drop the change'  # the option of a `plan-change` question that refuses the change


# the parts ---------------------------------------------------------------------------------------

def made(happened, now, effects, no_reply, error=None, **more):
    """The field `context` of a question."""
    return {'happened': happened, 'now': now, 'effects': list(effects), 'no_reply': no_reply,
            'error': error, **more}


def error_line(info, text, limit=ERROR_CHARS):
    """An error as the context can show it: one short line with no secret and no path of this computer,
    or None. info: the flow.json of the flow. The secrets go first: a path can be a part of one."""
    line = ini.scrub(common.one_line(text))
    return retry.clean(localpath.private(line, localpath.local_roots(info)), limit) or None


def session_file(session, name):
    return common.read_dict(common.state_root() / 'sessions' / str(session) / name) if session else {}


def session_error(session):
    """The last error of a session that failed, or None."""
    st = session_file(session, 'state.json')
    return st.get('last_error') if st.get('status') == 'failed' else None


def is_stop(option):
    return option.strip().lower() in STOPS


def stop_effect(flow, sid, info):
    """The effect of a stop answer of the owner."""
    return STOPS_ALL.format(flow=flow) + (ALSO_OTHERS if one_of_many(info, sid) else '')


def one_of_many(info, sid):
    """True for a story of `steps`: a timer that takes a stop answer blocks this story only."""
    return sid is not None and str(sid) in (info.get('steps') or {})


def no_reply(flow, sid, info, answer, never=False):
    """What no reply does to a question about a part of the flow. answer: the recommended option, or
    None; sid: its story, or None for the design stage; never: the question has no end."""
    if never:
        return WAITS
    if answer is None:
        return ENDS
    if not is_stop(answer):
        return TAKES.format(answer=answer) + ONE_TIME
    return BLOCKS.format(name=simplestory.name_of(sid), command=flows.requeue_command(flow, sid)) \
        if one_of_many(info, sid) else ENDS


# the questions of the driver ---------------------------------------------------------------------

def of_driver(flow, why, sid, session, options, recommend, never=False, error=None):
    """The context of the driver question `why` of the conductor. sid: the story (None: the design
    stage); session: the session that it is about, or None; recommend: the number of the recommended
    option, or None; never: it has no end; error: the error that the caller got, else the one of the
    failed session."""
    info = flows.load_flow(flow) or {}
    text = (DESIGN if sid is None else EPIC if epicstory.is_epic(sid) else STORY)[why]
    words = {'flow': flow, 'session': session, 'name': simplestory.name_of(sid)}
    effects = [stop_effect(flow, sid, info) if is_stop(option) else text.effects[option].format(**words)
               for option in options]
    answer = options[recommend - 1] if recommend else None
    reply = TAKES.format(answer=answer) + '.' if why == 'epic-no-pr' and answer \
        else no_reply(flow, sid, info, answer, never)
    return made(text.happened.format(**words), text.now.format(**words), effects, reply,
                error_line(info, error or session_error(session)))


def event_words(event, sid):
    return EVENTS.get(event, UNKNOWN_EVENT).format(name=simplestory.name_of(sid))


def of_decision(rec, options, recommend, lost=False):
    """The context of the driver question of a decision that gave up. rec: its record, or for a lost
    decision (lost) what its pointer keeps; options: the stop answer, then the new try."""
    flow, info = rec['flow'], flows.load_flow(rec['flow']) or {}
    sid = decidebudget.story_of(rec, info)
    end = ('The driver lost the record of the decision model for it, and the recovery gave no result.'
           if lost else 'A decision model looked at it and gave no answer that the driver can use.')
    problem = rec.get('problem')
    error = session_error((rec.get('subject') or {}).get('session')) \
        or (f'the decision model ended with: {problem}' if problem else None)
    return made(f"{event_words(rec.get('event'), sid)} {end}",
                'The driver never guesses the answer, so this part of the flow waits for you.',
                [stop_effect(flow, sid, info) if is_stop(option)
                 else 'The driver starts one more decision model for the same problem.'
                 for option in options],
                no_reply(flow, sid, info, options[recommend - 1] if recommend else None),
                error_line(info, error))


def login(tool):
    """The context of the question about a login that stopped working."""
    return made(f'The {tool} CLI does not accept its login any more, so the driver paused the run.',
                'Only you can log in. A new start of the run does not help.',
                ['The run goes on from the same step.'],
                'The run stays paused. It goes on when the driver sees that the login works. After the '
                'time `login_wait` it ends as `failed`.')


def blocked(info, name, item, step, go_on=False):
    """The context of the question about a step of the owner that `flow recover` found. info: the
    flow.json; name: the words of the part; item: the id of the item, which finds its question again;
    step: what the owner does; go_on: a yes of the owner is the whole step."""
    return made(f'The work of {name} stopped, and the driver has no safe way to continue it.',
                'The step can lose work or change a choice of yours, so only you can do it.',
                ['The next `AP flow recover` starts this session again, and it goes on from the same step.'
                 if go_on else
                 'The next `AP flow recover` looks at this work again. When your step is done, the work '
                 'goes on. Else you get this question again.',
                 'Nothing changes. This work stays as it is, and the other work of the flow goes on.'],
                f'{TAKES.format(answer=NOT_NOW)}, so nothing changes now. The next `AP flow recover` asks '
                'again.', item=item, step=error_line(info, step, STEP_CHARS))


# the plan of a SIMPLE flow -----------------------------------------------------------------------

def implement(options):
    """The context of the implement question. options: the places of the run (the recommended one is the
    first), then `Revise the plan` and `Stop here`."""
    return made('The plan is ready, and it passed the plan check.',
                'No run started yet. The code does not change before your answer.',
                [*['The run starts in this place at once. It writes the code, then the driver publishes '
                   'the work.'] * (len(options) - 2),
                 'No run starts. A decision model changes the plan as your text says. You then get a new '
                 'explanation and this question again.',
                 'No run starts, and the flow stops. The plan stays where it is, so you can run it later.'],
                f'{TAKES.format(answer=options[0])}, and the run starts.')


def change_text():
    """The context of the question what must change in the plan."""
    return made('You chose `Revise the plan`, and the answer did not say what must change.',
                'A decision model needs your text before it can change the plan.',
                ['The model puts your text into the plan. You then get a new explanation and the '
                 'implement question again. The answer `Stop here` stops the flow.'],
                'The plan stays as it is. The driver records a problem, and you get the implement '
                'question again.')


# the questions with no context of their caller ---------------------------------------------------

def of_question(q, prompt=None):
    """The context of the new question q whose caller gave none (`questions.add`). prompt: the open
    prompt of its session, or None."""
    info = flows.load_flow(q['flow']) or {}
    if q.get('design_review'):
        return start(q)
    if q.get('session'):
        return of_prompt(q, info, prompt or {})
    if q['from'].startswith(MODEL):
        return of_model(q, info)
    if q['decision'] == 'triage':
        return triage(q)
    return made(f"The sender `{q['from']}` has a question about the flow {q['flow']}.",
                'The sender needs your answer before its next step.',
                each(q, lambda option: 'The sender gets this answer and goes on with it.'),
                reply_of(q, 'and the sender goes on with it',
                         'The question ends, and the sender gets no answer.'))


def each(q, effect):
    """One effect for each option of q, or one for a question with no options (effect(None))."""
    return [effect(option) for option in q.get('options') or [None]]


def reply_of(q, then, ends):
    """What no reply does to the question q. then: the end of the sentence about the recommended answer;
    ends: the text for a question with none. `qshow.no_reply_lines` knows a time that the owner
    changes later."""
    answer = (q.get('recommend') or {}).get('summary')
    if q.get('never') or not answer and q.get('timeout') is None and q['decision'] != 'recovery':
        return WAITS
    return f'{TAKES.format(answer=answer)}, {then}.' if answer else ends


def start(q):
    """The context of the start question of an epic."""
    return made('The epic is written, and it passed the design check.',
                'No story starts before your yes. A yes counts for this text of the epic only.',
                ['The stories start in their order. Each one gets a plan, a run and a pull request into '
                 'the branch of the epic.',
                 'No story starts, and the flow stops. The file of the epic stays.'],
                reply_of(q, 'and the stories start', 'No story starts.'))


def triage(q):
    """The context of the triage question. An option that names an epic gives one (as
    `flowcmd.answered_kind` reads it)."""
    return made(f"The flow {q['flow']} is new, and the size of its task is not known.",
                'The driver starts no work before it knows this.',
                each(q, lambda option: 'A design session writes an epic with some stories. You see the '
                     'epic before a story starts.' if 'epic' in (option or '').lower() else
                     'A plan session writes one plan. You see the plan before the code changes.'),
                reply_of(q, 'and this work starts', 'No work starts.'))


def of_model(q, info):
    """The context of a question that a decision model asks about an event, from the record of the
    decision. A record that cannot be read gives the text of an unknown event."""
    match = decidestore.REF_RE.fullmatch(q['from'][len(MODEL):])
    rec = decidestore.read_safe(match['flow'], match['id'])[0] if match else None
    rec = rec or {}
    sid = decidebudget.story_of(rec, info) if rec else None

    def effect(option):
        if option and is_stop(option):
            return stop_effect(q['flow'], sid, info)
        if option and option.strip().lower() == DROP:
            return 'Nobody makes this change. The plan stays as it is.'
        return 'One more decision model gets this answer and applies it.'
    answer = (q.get('recommend') or {}).get('summary')
    reply = no_reply(q['flow'], sid, info, answer) if answer and is_stop(answer) else reply_of(
        q, 'and one more decision model applies it',
        'The question ends. The driver handles this as a problem that nobody solved.')
    return made(f"{event_words(rec.get('event'), sid)} A decision model looked at it.",
                'The model found a choice that only you can make.', each(q, effect), reply,
                error_line(info, session_error((rec.get('subject') or {}).get('session'))))


def of_prompt(q, info, prompt):
    """The context of a question about the open prompt of a session: a draft, or another question of the
    runner."""
    meta = session_file(q['session'], 'session.json')
    epic, name = meta.get('mode') in DESIGN_MODES, simplestory.name_of(simplestory.story_of(info, meta))
    work = 'run' if meta.get('kind') == 'run' else 'plan session'
    kind = 'design session' if epic else f'{work} of {name}'
    model = ' A decision model found that only you can decide this.' \
        if q['from'].startswith(MODEL) else ''
    reply = reply_of(q, 'and the session goes on',
                     'The question ends. The session has no safe answer, so it stops, and the driver '
                     'records a problem with your action.')
    if q['kind'] != 'draft':
        return made(f'The {kind} asked a question and waits.',
                    f'The work does not go on before it gets an answer.{model}',
                    each(q, lambda option: 'The session gets this answer and goes on with it.'), reply)
    file = 'epic' if epic else 'plan'
    problems = ' The draft has format problems: see the details file.' if prompt.get('problems_file') \
        else ''
    effects = {
        'accept': f'The session writes the {file} as the draft has it. The driver then checks the file.',
        'revise': 'The session changes the draft as your text says. You then get the new draft.',
        'edited': f'The session writes the {file} with your edit of the draft.',
        'reject': 'The epic is not written, and the flow stops.' if epic
        else 'The plan is not written. The driver then asks you what comes next.'}
    return made(f'The {kind} wrote a draft of the {file}.{problems}',
                f'The session writes the {file} only after your answer.{model}',
                each(q, effects.__getitem__), reply)

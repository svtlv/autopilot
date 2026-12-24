"""The kinds of the sessions whose prompts the conductor handles, and what one prompt is.

`DESIGN` is the design session and `PLAN` is the plan session of a story (or of a SIMPLE flow). A
`Kind` holds the names, the decision events and the draft question of such a session.

    kind_of(waiting, kind)      what the prompt needs: `login`, `supervisor`, `default`, `review`,
                                `draft` or `decision`
    handled_key(sid, waiting)   the key of the prompt in `handled` of the conductor record
    subject_of(sid, waiting)    the subject of its decision
    event_of(waiting, kind)     the event of its decision
    event_text(...)             the event text of the decision job
    open_changes(...)           the open change requests that the session can get
    review_tools(sid)           the executor and the external review tool of a plan session

Note: these functions read the session files and the change records. They write nothing, ask nothing and
start nothing: `conductprompt` acts on what they give, and gives each name again.

Layer: it imports `answers`, `capabilities`, `changes`, `common`, `conductanswer`, `decidejob`, `flows`,
`gate`, `patterns`, `simplestory` and `supervisor/`. `conductprompt` imports it.
"""
import hashlib
import json
from typing import NamedTuple, Optional

from . import (
    answers, capabilities, changes, common, conductanswer, decidejob, flows, gate, simplestory)
from .patterns import PLAN_CONTINUE_Q, START_STORY_Q
from .supervisor.prompts import fallback_answer

session_folder = conductanswer.session_folder


class Kind(NamedTuple):
    """What the prompt handler needs to know of the kind of a session."""
    name: str                    # the noun of the session in a log line: `design` or `plan`
    event: str                   # the decision event of a question prompt
    review_event: Optional[str]  # None: a review prompt takes the Story 3 default; else the
    #                              rules of the user, then a decision of this event
    draft_question: str          # the queue question of the draft
    draft_key: str               # the policy key of the draft question
    draft_reason: str            # its reason
    stop_reason: str             # the reason of the action `stop`


DESIGN = Kind('design', 'design-prompt', None, *decidejob.DRAFT_REVIEWS['design-prompt'],
              'the design session drafted the epic; the design check runs on the written file',
              'design decision stopped')
PLAN = Kind('plan', 'plan-prompt', 'review-choice', *decidejob.DRAFT_REVIEWS['plan-prompt'],
            'the plan session of the story drafted its plan; the plan check runs on the '
            'written file', 'plan decision stopped')
CHANGES_NOTE = ('The driver gives these changes to the work after this prompt. Take an answer that '
                'fits them.')


def handled_key(sid, waiting):
    """The key of a prompt in `handled`: `<session id>:<prompt id>:<sha1 of the JSON of
    answers.prompt_key>`.

    `prompt_key` is a dict (no JSON map key), and two prompts with the same kind, text and options
    share it. The prompt id is the seq of its own event, so it is unique only in its session: a
    resumed design session has a new folder whose seq starts again, so the key names the session
    (sid: the session that shows the prompt, `guard.newest` of the design session)."""
    key = json.dumps(answers.prompt_key(waiting), sort_keys=True, ensure_ascii=False)
    return f"{sid}:{waiting.get('id')}:{hashlib.sha1(key.encode('utf-8')).hexdigest()}"


def kind_of(waiting, kind=DESIGN):
    """What the prompt needs: `login`, `supervisor`, `default`, `review`, `draft` or `decision`.
    A review prompt of the design kind with no default answer (none is known) goes to a decision
    model; each review prompt of the plan kind is a `review` (the rules, else a decision)."""
    if waiting.get('login'):
        return 'login'
    question = waiting.get('question') or ''
    if START_STORY_Q in question or PLAN_CONTINUE_Q in question:
        return 'supervisor'
    if waiting.get('review') and kind.review_event:
        return 'review'
    if waiting.get('review') and fallback_answer(waiting):
        return 'default'
    if waiting.get('kind') == 'draft':
        return 'draft'
    return 'decision'


def review_tools(sid):
    """(executor, external review tool) of the plan session sid: the CLIs behind `Same agent`
    and `External reviewer` of its review pick."""
    meta = common.read_json(session_folder(sid) / 'session.json', {}) or {}
    cli_args = list(meta.get('argv') or [])[1:]
    tool = gate.flag_value(cli_args, '--external-review-tool') \
        or capabilities.review_tool(gate.effective_config(meta.get('repo'), cli_args))
    return meta.get('executor') or 'claude', tool


def open_changes(flow, sid, kind=DESIGN):
    """The open change requests that the session sid can get, oldest first: of its story (of the
    virtual one for a session with no step in a simple flow), or for the design session the ones of
    the flow."""
    if kind is DESIGN:
        return [view for view in changes.pending(flow) if view['target'] == 'flow']
    meta = common.read_json(session_folder(sid) / 'session.json', {}) or {}
    story = simplestory.story_of(flows.load_flow(flow), meta)
    return changes.pending(flow, story) if story is not None else []


def subject_of(sid, waiting):
    subject = {'session': str(sid), 'prompt': str(waiting.get('id'))}
    if waiting.get('kind') == 'draft' and waiting.get('edited_file'):
        state = common.read_json(session_folder(sid) / 'state.json', {}) or {}
        if (state.get('repo_draft') or {}).get('path') == waiting['edited_file']:
            subject['review'] = 'draft'
    return subject


def event_of(waiting, kind=DESIGN):
    """The decision event of the prompt: `review-choice` for a review prompt of a plan session,
    else the event of the kind."""
    return kind.review_event if kind.review_event and waiting.get('review') else kind.event


def event_text(sid, waiting, kind=DESIGN, left=()):
    """The event text of the job: the ids, the question, its options, the default of a review
    prompt and the open changes of the user (left) in one bounded line."""
    lines = [f"The {kind.name} session {sid} waits on its prompt {waiting.get('id')} "
             f"({waiting.get('kind')}).",
             f'Question: {answers.describe_prompt(waiting)}']
    options = waiting.get('options') or waiting.get('actions') or []
    lines += [f'{n}) {option}' for n, option in enumerate(options, start=1)]
    default = (waiting.get('review') or {}).get('default')
    if default:
        lines.append(f"The default answer: {default.get('answer')} ({default.get('reason')})")
    if waiting.get('kind') == 'draft':
        meta = common.read_json(session_folder(sid) / 'session.json', {}) or {}
        lines.append(f"Task: {meta.get('target') or ''}")
        for label, key in (('Review file', 'edited_file'), ('Runner copy', 'draft_file'),
                           ('Format problems', 'problems_file')):
            if waiting.get(key):
                lines.append(f'{label}: {json.dumps(waiting[key], ensure_ascii=False)}')
    if left:
        lines += [changes.block(left), CHANGES_NOTE]
    return '\n'.join(lines)

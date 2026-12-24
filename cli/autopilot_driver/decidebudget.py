"""The decision starts of a story (Story 14).

The driver counts the starts of the decision models for each story, not for the whole flow. A story
that spent its `story_decision_starts` (`[limits]`, `retry`) gets no more, and the other stories go on. The
decisions of no story (the design stage and the flow) form one more group with the same limit.

    story_of(rec, info)         the `story` of the record, else the story of the session of its
                                subject, else None (the group of no story)
    session_story(flow, sid, info)  the story of the session sid of the flow, else None
    session_has_start(flow, sid)    `starts_left` for the story of that session
    story_starts(flow, story)   the starts of that story, of every decision; the flow loads once
    granted(rec)                the starts that an accepted retry of the owner added to the decision
                                (`grant` of its record, `fixtries`): they do not count
    grant_used(flow, qid)       True when a decision holds the grant of the question qid
    limit(flow)                 `story_decision_starts` of the flow
    starts_left(flow, story)    True while the count is below the limit
    has_start(rec, info)        a start of its grant, or `starts_left` for the story of one record
    timed(rec, info)            True when the story of the record is a story of `steps`: the driver
                                question of its decision has a timer, which blocks that story only

A plan prompt or a review choice has no `story` in its subject, so its record counts for the story
of its session. An old record with no `story` key counts the same way, with no migration. A start
that `decide.legacy_repair` replaced still counts: it bounds the cost. This module reads the
records and writes nothing.
"""
import re

from . import common, decidecheck, flows, retry, simplestory

FOLDER_RE = re.compile(r'd[0-9]+')  # the folder of one decision in `<flow dir>/decisions/`
BLOCKS_ONLY = 'No reply blocks this story only.'  # the last sentence of the reason of a timed question


def session_story(flow, sid, info):
    """The story that the session sid of the flow counts for, or None (the group of no story, also
    a session of another flow). info: the flow.json of the flow (a SIMPLE flow gives the virtual
    story to a session with no step)."""
    meta = decidecheck.session_files(sid)[0]
    return simplestory.story_of(info, meta) if meta and meta.get('flow') == flow else None


def story_of(rec, info):
    """The story that a decision record counts for, or None for a decision of no story."""
    story = rec.get('story')
    if story:
        return str(story)
    return session_story(rec.get('flow'), (rec.get('subject') or {}).get('session'), info)


def records(flow):
    """The record of each decision of the flow that can be read."""
    root = common.flow_dir(flow) / 'decisions'
    found = (common.read_json(d / 'decision.json', {}) for d in root.iterdir()
             if FOLDER_RE.fullmatch(d.name)) if root.is_dir() else ()
    return (rec for rec in found if isinstance(rec, dict))


def grant_of(rec):
    """The grant of the decision record ({question, by, starts}), or {}."""
    grant = rec.get('grant')
    return grant if isinstance(grant, dict) else {}


def granted(rec):
    """The starts that the grant of the decision record adds."""
    return grant_of(rec).get('starts') or 0


def grant_used(flow, qid):
    """True when a decision of the flow started for the answer to the question qid."""
    return any(grant_of(rec).get('question') == qid for rec in records(flow))


def story_starts(flow, story):
    """The decision starts so far of one story of the flow, of every decision, with no granted
    start. story None: the decisions of no story. The flow loads once, whatever the number of
    records."""
    info = flows.load_flow(flow) or {}
    want = None if story is None else str(story)
    return sum(max(0, len(rec.get('starts') or []) - granted(rec)) for rec in records(flow)
               if story_of(rec, info) == want)


def limit(flow):
    """`story_decision_starts` of the flow."""
    return retry.story_start_limit(retry.repo_of(flow), flow)[0]


def starts_left(flow, story):
    """True while the story has a decision start left."""
    return story_starts(flow, story) < limit(flow)


def has_start(rec, info=None):
    """True while the decision record has a start of its grant, or its story has one left. info: the
    flow.json, when the caller has it."""
    if len(rec.get('starts') or []) < granted(rec):
        return True
    info = (flows.load_flow(rec['flow']) or {}) if info is None else info
    return starts_left(rec['flow'], story_of(rec, info))


def session_has_start(flow, sid):
    """`starts_left` for the story of the session sid: the conductor asks it before it starts a
    decision for a prompt of that session."""
    return starts_left(flow, session_story(flow, sid, flows.load_flow(flow) or {}))


def timed(rec, info=None):
    """True when the story of the decision record is a story of `steps` in flow.json: the driver
    question of a decision that gave up has the timer then (its stop answer blocks that story only,
    and the other stories go on). A decision of no story, of the SIMPLE story or of the epic has no
    other story to go on: its question has no timer, so the flow never stops by a timer."""
    info = (flows.load_flow(rec['flow']) or {}) if info is None else info
    story = story_of(rec, info)
    return story is not None and story in (info.get('steps') or {})

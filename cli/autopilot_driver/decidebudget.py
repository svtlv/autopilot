"""The decision starts of a story (Story 14).

The driver counts the starts of the decision models for each story, not for the whole flow. A story
that spent its `story_decision_starts` (`[limits]`, `retry`) gets no more, and the other stories go on. The
decisions of no story (the design stage and the flow) form one more group with the same limit.

    story_of(rec, info)         the `story` of the record, else the story of the session of its
                                subject, else None (the group of no story)
    session_story(flow, sid, info)  the story of the session sid of the flow, else None
    session_has_start(flow, sid)    `starts_left` for the story of that session
    story_starts(flow, story)   the starts of that story, of every decision; the flow loads once
    starts_of(flow, did, info)  (story, starts) of one decision, also when its record cannot be read
    kept_starts(flow, did, info)  the same with no look at the record
    model_sessions(flow, did)   the sessions of the models of one decision, oldest first
    granted(rec)                the starts that an accepted retry of the owner added to the decision
                                (`grant` of its record, `fixtries`): they do not count
    kept_grant(flow, did)       that grant, also when the record cannot be read (`starts.json`)
    grant_used(flow, qid)       True when a decision holds the grant of the question qid
    limit(flow)                 `story_decision_starts` of the flow
    starts_left(flow, story)    True while the count is below the limit
    has_start(rec, info)        a start of its grant, or `starts_left` for the story of one record
    timed(rec, info)            True when the story of the record is a story of `steps`: the driver
                                question of its decision recommends the stop answer, which blocks
                                that story only
    no_option(reason)           the reason of a question with no recommended option: it says what the
                                driver does when no reply comes (`NO_REPLY`)

A plan prompt or a review choice has no `story` in its subject, so its record counts for the story
of its session. An old record with no `story` key counts the same way, with no migration. A start
that `decide.legacy_repair` replaced still counts: it bounds the cost. A decision whose record
cannot be read counts with its `starts.json`, and with neither file with the sessions of its models.
This module reads the records and writes nothing.
"""
import re

from . import decidecheck, decidelaunch, decidestore, flows, retry, simplestory

FOLDER_RE = re.compile(r'd[0-9]+')  # the folder of one decision in `<flow dir>/decisions/`
BLOCKS_ONLY = 'No reply blocks this story only.'  # the last sentence of the reason of a timed question
# the last sentence of the reason of a question with no recommended option (`askdeadline` ends it)
NO_REPLY = 'With no reply, the driver records a problem and goes on.'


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


def model_sessions(flow, did):
    """The sessions of the models of one decision (`flows.session_entry`), oldest first, also the
    ones that resume another one."""
    ref = decidestore.ref_of(flow, did)
    return [s for s in flows.flow_sessions(flow)
            if decidelaunch.is_decide(s['kind']) and s['target'] == ref]


def launch_story(rec):
    """The story for the meta of a model session (`budget_story`): the subject of a prompt names
    none, and `kept_starts` reads it when both files of the decision are lost."""
    kept = decidestore.read_starts(rec['flow'], rec['id'])
    return story_of(kept or rec, flows.load_flow(rec['flow']) or {})


def starts_of(flow, did, info):
    """(story, number of starts) of one decision: the larger number of its record and of its
    `starts.json`. A record that cannot be read: `kept_starts`."""
    rec = decidestore.read_safe(flow, did)[0]
    if rec is None:
        return kept_starts(flow, did, info)
    kept = decidestore.read_starts(flow, did)
    return story_of(rec, info), max(len(rec['starts']), kept.get('starts', 0))


def kept_starts(flow, did, info):
    """`starts_of` with no record: its `starts.json`, else the sessions of its models. A session
    that resumes another one is no start."""
    kept = decidestore.read_starts(flow, did)
    if kept:
        return story_of(kept, info), kept['starts']
    metas = [decidecheck.session_files(s['session'])[0] for s in model_sessions(flow, did)]
    begun = [meta for meta in metas if not meta.get('restore_from')]
    found = (meta.get('budget_story') or meta.get('story') for meta in begun)
    story = next((str(one) for one in found if one), None)
    return story or simplestory.story_of(info, begun[0] if begun else {}), len(begun)


def decision_ids(flow):
    """The id of each decision folder of the flow."""
    root = decidestore.decisions_dir(flow)
    return [d.name for d in root.iterdir() if FOLDER_RE.fullmatch(d.name)] if root.is_dir() else []


def grant_of(rec):
    """The grant of the decision record ({question, by, starts}), or {}."""
    grant = rec.get('grant')
    return grant if isinstance(grant, dict) else {}


def granted(rec):
    """The starts that the grant of the decision record adds."""
    return grant_of(rec).get('starts') or 0


def kept_grant(flow, did):
    """`grant_of` for a decision id. A record that cannot be read: its `starts.json`."""
    return grant_of(decidestore.read_safe(flow, did)[0] or decidestore.read_starts(flow, did))


def grant_used(flow, qid):
    """True when a decision of the flow started for the answer to the question qid."""
    return any(kept_grant(flow, did).get('question') == qid for did in decision_ids(flow))


def story_starts(flow, story):
    """The decision starts so far of one story of the flow, of every decision, with no granted
    start. story None: the decisions of no story. The flow loads once, whatever the number of
    records."""
    info = flows.load_flow(flow) or {}
    want = None if story is None else str(story)
    total = 0
    for did in decision_ids(flow):
        of, count = starts_of(flow, did, info)
        if of == want:
            total += max(0, count - (kept_grant(flow, did).get('starts') or 0))
    return total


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


def no_option(reason):
    """reason with the sentence `NO_REPLY` at its end, once: a question that is asked again takes the
    reason of the old one."""
    return reason if reason.endswith(NO_REPLY) else f"{reason.rstrip('.')}. {NO_REPLY}"


def timed(rec, info=None):
    """True when the story of the decision record is a story of `steps` in flow.json: the driver
    question of a decision that gave up recommends the stop answer then (it blocks that story only,
    and the other stories go on). A decision of no story, of the SIMPLE story or of the epic has no
    other story to go on: its question recommends a new try, or nothing (`decideask.option`)."""
    info = (flows.load_flow(rec['flow']) or {}) if info is None else info
    story = story_of(rec, info)
    return story is not None and story in (info.get('steps') or {})

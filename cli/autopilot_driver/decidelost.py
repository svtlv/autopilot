"""A past decision whose record (`decisions/<id>/decision.json`) cannot be read.

`decide.advance` reads the record two times: before the lock of the decision and inside it. A failed
read raises nothing, because it must not end the conductor. It comes here, with no lock held:

    read fails ──► the state of its tries (`retry`, step `record`, cause = the decision id)
                      │ new, ready ──► count one failed try, `read-<n>`
                      │ waiting    ──► count nothing: `record_retry_delay` is not over
                      │ trying     ──► that same try failed
                      │ spent      ──► count nothing; missing or damaged, and a valid copy in the
                      │                state mirror? ──► restore it, and `decide` reads it again
                      ▼
                   the view `unreadable`

Note: `unreadable` means "wait". The caller reads the decision again in its next pass, and the other
stories go on. A model of the decision can still run. The id of a try is its number, so a restart of
the conductor or a second caller counts no try two times. The mirror comes last, because its copy
can be older than a record that only one read could not get.

Layer: it imports `common`, `decidebudget`, `decidestore`, `flows`, `mirror`, `retry` and
`sessions`. `decide` imports it.
"""
from . import common, decidebudget, decidestore, flows, mirror, retry, sessions

STEP = 'record'  # the step of the retry rule
UNREADABLE = 'unreadable'


def failed_read(flow, did, why):
    """The view of a decision whose record cannot be read now, or None when the state mirror gave
    the record back. why: the class of `read_safe`."""
    story = decidebudget.kept_starts(flow, did, flows.load_flow(flow) or {})[0]
    if common.flow_dir(flow).is_dir():  # a flow that is gone gets no new folder for its tries
        tries = count(flow, did, story, why)
        if tries['state'] == 'spent' and why != decidestore.DENIED \
                and mirror.restore_record(flow, did):
            return None
    return view(flow, did, story, UNREADABLE, why)


def count(flow, did, story, why):
    """Count the failed read of this pass (the diagram above) and give the view of its tries. Each
    counted try has one note in the flow log."""
    key = flow, STEP, story or 'flow', did
    tries = retry.check(*key)
    if tries['state'] in ('new', 'ready'):
        tries = retry.failed(*key, f"read-{tries['used'] + 1}")
        ref = decidestore.ref_of(flow, did)
        common.log_decision(common.flow_dir(flow), kind='note', by='autopilot', decision=ref,
                            text=f'the record of decision {ref} cannot be read',
                            reason=f"{why}: try {tries['used']} of {1 + tries['retries']}")
    elif tries['state'] == 'trying':
        tries = retry.failed(*key, f"read-{tries['used']}")
    return tries


def live_session(flow, did):
    """The newest session of the decision that can still run, or None."""
    return next((s['session'] for s in reversed(decidebudget.model_sessions(flow, did))
                 if s['status'] not in sessions.ENDED), None)


def view(flow, did, story, state, why=None):
    """The view of a decision with no record: the keys of `decide.view` that a caller reads. An
    unknown value is None, {} or []."""
    return {'id': did, 'ref': decidestore.ref_of(flow, did), 'flow': flow, 'event': None,
            'subject': {}, 'story': story, 'state': state, 'outcome': None,
            'qid': None, 'driver_question': None, 'session': live_session(flow, did),
            'problem': why, 'abandoned': None, 'starts': []}

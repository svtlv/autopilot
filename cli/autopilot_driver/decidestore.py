"""The record of a decision of the decision model (Story 10): its ref, its folder
`<flow_dir>/decisions/<id>/`, `decision.json`, its lock and its log lines. `decide` moves the
record; this module only reads and writes it.

`read_safe` is the read of a past decision: it raises nothing, and it says why it has no record
(`missing`, `damaged` or `denied`). `read_record` is for a caller that reports a wrong id.

`read_job` gives the event of a decision from its `job.md`, and `save_pointer` writes the end of a
decision whose record was lost (`decidelost`).

`starts.json` is beside the record: the flow, the story, the session of the subject, the number of
the starts and the grant of an accepted retry. `save` writes it first, so the budget of the story
(`decidebudget`) also counts a decision whose record cannot be read.

`next_id` gives the id of a new decision: no id comes a second time, also when its folder is lost."""
import json
import os
import re

from . import common, decidejob, decidelaunch

REF_RE = re.compile(r'(?P<flow>[A-Za-z0-9][A-Za-z0-9._-]*)\.(?P<id>d[0-9]+)')
OUT_DIR = decidelaunch.OUT_DIR  # the folder of a decision that the model may write: result.json
RECORD, STARTS, JOB = 'decision.json', 'starts.json', 'job.md'
STATES = ('starting', 'running', 'waiting', 'lost', 'checking', 'asking', 'settled')
# the states of a view that moves no more: `settled`, or an end of the recovery of a lost record
ENDED = ('settled', decidelaunch.CLOSED, decidelaunch.UNRECOVERED)
MISSING, DAMAGED, DENIED = 'missing', 'damaged', 'denied'  # why a record cannot be read


class DecisionError(ValueError):
    """A wrong call: an unknown flow, event or decision, or a missing subject key."""


def ref_of(flow, did):
    return f'{flow}.{did}'


def parse_ref(ref):
    """(flow, id) of a decision ref `<flow>.d<N>`."""
    match = REF_RE.fullmatch(ref or '')
    if not match:
        raise DecisionError(f'bad decision id {ref!r}: it looks like <flow>.d<N>')
    return match['flow'], match['id']


def decisions_dir(flow):
    return common.flow_dir(flow) / 'decisions'


def next_id(flow):
    """The id of a new decision, above each id that the flow gave before. The caller holds the ids
    lock. A folder can be lost while a caller still has its ref, and that caller would follow the new
    decision as its own. So the refs of the flow log count too: each start has a line there."""
    log_file = common.flow_dir(flow) / 'decisions.jsonl'
    if not log_file.exists():
        common.on_lost(log_file)
    refs = [ref_of(flow, d.name) for d in decisions_dir(flow).iterdir()]
    refs += [str(entry.get('decision')) for entry in common.read_jsonl(log_file)]
    found = [match for match in map(REF_RE.fullmatch, refs) if match and match['flow'] == flow]
    return f"d{max((int(match['id'][1:]) for match in found), default=0) + 1}"


def folder(flow, did):
    return decisions_dir(flow) / did


def result_file(flow, did):
    """The result file of the model: the only file in the one folder it may write."""
    return folder(flow, did) / OUT_DIR / 'result.json'


def valid_start(start):
    """True for a start that `decide` can follow: it names its session, or it failed with none."""
    if not isinstance(start, dict):
        return False
    sid = start.get('session', 0)
    return isinstance(sid, str) or sid is None and bool(start.get('problem'))


def valid_subject(subject, event):
    """True for a subject that the driver can use: each value is a text (`decide.subject_of`), the
    keys of the event are there, and a session is an id."""
    return all(isinstance(value, str) for value in subject.values()) \
        and all(subject.get(key) for key in decidejob.EVENTS[event].subject) \
        and ('session' not in subject or bool(common.FLOW_ID_RE.fullmatch(subject['session'])))


def valid(rec, flow, did):
    """True for a record of this decision that `decide` can move. It asks only for fields that a
    record of 2.2.1 has too."""
    if not isinstance(rec, dict) or not isinstance(rec.get('subject'), dict):
        return False
    starts, job = rec.get('starts'), rec.get('job')
    if (rec.get('id'), rec.get('flow'), rec.get('ref')) != (did, flow, ref_of(flow, did)) \
            or rec.get('event') not in tuple(decidejob.EVENTS) or rec.get('state') not in STATES \
            or not (isinstance(starts, list) and all(map(valid_start, starts))) \
            or not valid_subject(rec['subject'], rec['event']):
        return False
    # a launched session: its folder and command start it again
    if any(s['session'] for s in starts) and not (
            isinstance(rec.get('folder'), str) and isinstance(rec.get('command'), dict)):
        return False
    return isinstance(job, str) and bool(job)


def read_safe(flow, did):
    """(record, None), or (None, why): MISSING, DAMAGED (no JSON, or no valid record of this
    decision) or DENIED (an access error: the file can be a good record)."""
    path = folder(flow, did) / RECORD
    try:
        if not path.exists():
            common.on_missing(common.flow_dir(flow))  # a lost state folder: the mirror has it
        rec = common.read_json(path)
        if not valid(rec, flow, did):  # it gives one default for each failure: read again
            rec = json.loads(path.read_bytes())
    except FileNotFoundError:
        return None, MISSING
    except OSError:
        return None, DENIED
    except ValueError:
        return None, DAMAGED
    return (rec, None) if valid(rec, flow, did) else (None, DAMAGED)


def read_record(flow, did):
    path = folder(flow, did) / RECORD
    if not path.exists():
        common.on_missing(common.flow_dir(flow))  # a lost state folder: the mirror brings it back
    rec = common.read_json(path)
    if not isinstance(rec, dict):
        raise DecisionError(f'unknown decision: {ref_of(flow, did)}')
    return rec


def read_starts(flow, did):
    """`starts.json` of the decision ({flow, story, subject: {session}, starts}); {} for none, or
    for a file that is not valid."""
    kept = common.read_json(folder(flow, did) / STARTS)
    if isinstance(kept, dict) and kept.get('flow') == flow \
            and isinstance(kept.get('subject'), dict) and type(kept.get('starts')) is int:
        return kept
    return {}


def read_job(flow, did):
    """The parts of `job.md` of the decision (`decidejob.parse_job`), or None: the file is gone, it
    has another form, or it belongs to another decision. A lost file comes back from the state
    mirror first."""
    path = folder(flow, did) / JOB
    if not os.path.exists(path):  # it raises nothing, also with no access to the folder
        common.on_lost(path)
    try:
        found = decidejob.parse_job(path.read_bytes().decode('utf-8'))
    except (OSError, ValueError):
        return None
    return found if found and (found['flow'], found['decision']) == (flow, ref_of(flow, did)) \
        else None


def save_pointer(flow, did, data):
    """Write `replaced.json` of a decision whose record was lost (`decidelaunch.pointer` reads it).
    data: `state`, `event`, `subject`, `story`, `ref` (the new decision), `problem`, `stopped` (the
    sessions that the recovery stopped) and `question` (`decidelost.ask`)."""
    common.write_json(folder(flow, did) / decidelaunch.POINTER, data)


def save(rec, story=None):
    """Write the record, and `starts.json` before it: a kill between the two counts a start too
    much, never one too few. The number never goes down: an older record can come back. story: the
    story of the subject session, for a record that names none. `starts.json` keeps it, because the
    session can be gone when the record is lost."""
    flow, did = rec['flow'], rec['id']
    old = read_starts(flow, did)
    new = {'flow': flow, 'story': rec.get('story') or old.get('story') or story,
           'subject': {'session': rec['subject'].get('session')},
           'starts': max(len(rec['starts']), old.get('starts', 0)),
           **({'grant': rec['grant']} if rec.get('grant') else {})}
    if new != old:
        common.write_json(folder(flow, did) / STARTS, new)
    common.write_json(folder(flow, did) / RECORD, rec)


def record_lock(flow, did, **how):
    """The lock of one decision: one start, advance or repair at a time (how: `file_lock`)."""
    return common.file_lock(folder(flow, did) / 'decision.lock', **how)


def log(rec, **entry):
    common.log_decision(common.flow_dir(rec['flow']), decision=rec['ref'], **entry)

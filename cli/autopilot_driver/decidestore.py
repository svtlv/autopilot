"""The record of a decision of the decision model (Story 10): its ref, its folder
`<flow_dir>/decisions/<id>/`, `decision.json`, its lock and its log lines. `decide` moves the
record; this module only reads and writes it."""
import re

from . import common, decidelaunch

REF_RE = re.compile(r'(?P<flow>[A-Za-z0-9][A-Za-z0-9._-]*)\.(?P<id>d[0-9]+)')
OUT_DIR = decidelaunch.OUT_DIR  # the folder of a decision that the model may write: result.json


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


def folder(flow, did):
    return decisions_dir(flow) / did


def result_file(flow, did):
    """The result file of the model: the only file in the one folder it may write."""
    return folder(flow, did) / OUT_DIR / 'result.json'


def read_record(flow, did):
    path = folder(flow, did) / 'decision.json'
    if not path.exists():
        common.on_missing(common.flow_dir(flow))  # a lost state folder: the mirror brings it back
    rec = common.read_json(path)
    if not isinstance(rec, dict):
        raise DecisionError(f'unknown decision: {ref_of(flow, did)}')
    return rec


def save(rec):
    common.write_json(folder(rec['flow'], rec['id']) / 'decision.json', rec)


def record_lock(flow, did, **how):
    """The lock of one decision: one start, advance or repair at a time (how: `file_lock`)."""
    return common.file_lock(folder(flow, did) / 'decision.lock', **how)


def log(rec, **entry):
    common.log_decision(common.flow_dir(rec['flow']), decision=rec['ref'], **entry)

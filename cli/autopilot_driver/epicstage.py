"""The news lines of the epic gate (Story 14, Part B): the stage `final checks` of the final pull
request, as the user reads it.

The conductor (`conductepic`) writes each news line as a note of the flow log. The note has fixed
text, ids and one more key: `epic_stage` (one of `LINES`). `epic_ref` is an id that makes a line new
(a decision, a commit). The readers here make the one view of the stage for four places:

    conductepic ── write ──►  flows/<flow>/decisions.jsonl  (a note with `epic_stage`)
                                  │
        flow next      ◄── line ──┤  one update line for each new note (`flowwatch`)
        flow status    ◄── view ──┤  the stage and its reason (`flowcmd`)
        flow recover   ◄── place ─┤  the stage in the text of a lost conductor (`recover`)
        terminal report ◄── last ─┘  `ready to merge`, or the reason (`termhead`)

Note: the log is the state. A restart of the conductor reads it again, so a line that exists is
not written a second time. A kill between a change and its line can lose that line, and never
repeats it.

Rules:
- A line is written once for each change. `write` skips a line that has the id and the ref of the
  last line (a wait that repeats gives one line), and `ever` skips a line that the log has at all
  (the start line `final checks`).
- Each text and reason holds fixed words and ids only: no repository text, no name of a check and no
  output of a tool.
- The module reads and writes the flow log only (`common.log_decision`). It has no state of its own.

Layer: it imports `common` only; `conductepic`, `conductepicend`, `flowwatch`, `flowcmd`, `recover`,
`reportmodel` and `termhead` import it.
"""
from . import common

FINAL, BASE, CONFLICT, CHECKS, READY, WAITING, REPORT = (
    'final-checks', 'base-merged', 'conflict-fixed', 'checks-fixed', 'ready', 'waiting', 'report')
STAGE = 'final checks'  # the name of the stage while the flow is not done
USER = 'user'  # the ref of a `final-checks` line that says only the user can act now
MARK = '◆'  # the start of an update line

# id: (label, the fixed text of the note)
LINES = {
    FINAL: ('final checks', 'the conductor checks the final pull request'),
    BASE: ('base merged into the epic branch', 'the base is merged into the epic branch'),
    CONFLICT: ('conflict corrected', 'the conflict of the epic is corrected'),
    CHECKS: ('checks corrected', 'the checks of the epic are corrected'),
    READY: ('ready to merge', 'the final pull request is ready to merge'),
    WAITING: ('waiting for the host', 'the final pull request waits for the host'),
    REPORT: ('explanation of the changes', 'a model writes the explanation for the final report'),
}
REASON_LIMIT = 200  # characters of a reason in a line


def text(key):
    """The fixed text of the note of the line `key`."""
    return LINES[key][1]


def label(key):
    """The short name of the line `key`."""
    return LINES[key][0]


def known(entry):
    """True for a flow log entry that is a news line of the gate."""
    return entry.get('kind') == 'note' and entry.get('epic_stage') in LINES


def entries(flow):
    """The news lines of the flow log, oldest first (each is the dict of the log entry)."""
    return [d for d in common.read_jsonl(common.flow_dir(flow) / 'decisions.jsonl') if known(d)]


def last(found, request=False):
    """The newest news line of `found` (log entries of any kind), or None. request: only a line that
    says something about the final request, so not the start of the report model."""
    lines = [d for d in found or () if known(d) and not (request and d['epic_stage'] == REPORT)]
    return lines[-1] if lines else None


def write(flow, key, reason, ref=None, ever=False):
    """Write the news line `key` with the note text and `reason`; True when it wrote one.

    ref: an id that makes the line new, so one stage can have more than one line (a decision, a
    commit). A line with the id and the ref of the last news line is not written again. ever: the
    log may hold the line (with this ref) at any place: the start of the gate gives one line."""
    old = entries(flow)
    seen = old if ever else old[-1:]
    if any(d['epic_stage'] == key and d.get('epic_ref') == ref for d in seen):
        return False
    extra = {'epic_ref': ref} if ref else {}
    common.log_decision(common.flow_dir(flow), kind='note', by='autopilot', text=text(key),
                        reason=reason, epic_stage=key, **extra)
    return True


def line(entry):
    """The update line of `flow next` for a news line: `◆ ready to merge: <reason>`."""
    reason = common.one_line(entry.get('reason'))[:REASON_LIMIT]
    return f"{MARK} {label(entry['epic_stage'])}" + (f': {reason}' if reason else '')


def view(entry):
    """The part of `flow status` for the newest news line: the stage and its reason, or None.

    `ready` says that the gate found the final request ready for a merge."""
    if not entry:
        return None
    key = entry['epic_stage']
    return {'stage': STAGE, 'news': label(key), 'ready': key == READY,
            'reason': common.one_line(entry.get('reason'))[:REASON_LIMIT] or None,
            'since': entry.get('t')}


def place(flow, info=None):
    """The words that name the stage in the text of `flow recover`, or None: `final checks of the
    epic: waiting for the host (<reason>)`. Only a flow that is not done has a stage."""
    if (info or {}).get('state') == 'done':
        return None
    shown = view(last(entries(flow)))
    if not shown:
        return None
    return f"{shown['stage']} of the epic: {shown['news']}" + (
        f" ({shown['reason']})" if shown['reason'] else '')

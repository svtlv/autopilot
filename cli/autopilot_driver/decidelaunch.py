"""The launch rules of a session of kind `decide`: a decision model (Story 10), and of the kind
`report`: a report model (`reportlaunch`).

A decision model is a headless `claude -p` or `codex exec`. Its supervisor starts it once
(`supervisor/decision.py`). It runs no ralphex runner, so the ralphex parts of a launch, of a
resume and of the watchdog do not apply to it:

    command       the argv and its keys for `sessions.launch_session`, in place of
                  `sessions.ralphex_command`: from `extra['command']` at a start, else from the
                  session.json of `restore_from` (a resume or a watchdog restart). A decision
                  model whose program is gone is an error: ralphex never replaces it. A resume
                  makes the result folder `OUT_DIR` again (a restore from the mirror brings
                  back files only)
    prepare       the extra of the session: no `command` key, no `step` key (a decide session is
                  not the session of a story step), and `wake` `off` (the session sends no line
                  of its own; the one `⚠` line of a failed route comes from `decideroute`)
    resume_skips  a resume skips the checks of a story run (`uncommitted.resume_lost`,
                  `control.check_work`, `control.record_session`)
    orphan_view   the meta that the orphan check of a resume compares with a process: its target
                  is the job file, which the prompt names as one word

    pointer       `replaced.json` of a decision whose record was lost (`decidelost` writes it): its
                  `state` says which decision counts. It lives here, since `resume_refusal` reads it
                  first: no session of a replaced decision runs again

The meta of a decide session also holds `decision` (the decision ref `<flow>.d<N>`, which is the
target too), `job` (the path of `job.md` that the prompt names), `story` (or None) and
`timeout_s`.

A report session follows the same launch rules (`is_model`), with three differences. Its argv may
hold an empty argument (`--tools ""`). It has no resume, so its command comes only from
`extra['command']`. Its meta holds `input` (the file that the model reads on standard input) and
`timeout_s`, and its target is the identifier of the start.

A report session is no work of the flow. The watchdog, `AP resume` and `flow resume` never start it
again (`ONE_START`), `flow recover` and `flow next` name no lost one, and an account switch leaves it
alone. `flow stop` and the end pass stop it. `flow pause` and the end that a conductor makes do not.

Layer: below `sessions`, `control`, `watchdog`, `flowwatch`, `recover` and `supervisor`. It
imports neither `sessions` nor `watchdog`.
"""
import contextlib
import json
import os
from pathlib import Path
import shutil

from . import common

KIND = 'decide'
REPORT = 'report'  # a report model: it writes the explanation of the final report
ONE_START = 'a report model starts one time for each end of its flow'  # why nobody starts it again
# the keys of session.json that the command gives
COMMAND_KEYS = ('argv', 'cli_args', 'executor', 'runner_command', 'policy')
DROPPED = ('command', 'step')  # the extra keys that a decide session never records
OUT_DIR = 'out'  # the folder of a decision, beside its job.md, that the model may write
DETAIL_CHARS = 300  # of the error of a failed launch
POINTER = 'replaced.json'  # beside decision.json: the end of a decision whose record was lost
# the states of the pointer. PENDING: the recovery goes on. OLD: the record came back and counts
# again. REPLACED: the decision `ref` counts. The other two are the ends with no new decision
PENDING, OLD, REPLACED, CLOSED, UNRECOVERED = 'pending', 'old', 'replaced', 'closed', 'unrecovered'
POINTER_STATES = (PENDING, OLD, REPLACED, CLOSED, UNRECOVERED)


def kind_of(meta_or_kind):
    """The kind of a session meta, or the kind itself."""
    return meta_or_kind.get('kind') if isinstance(meta_or_kind, dict) else meta_or_kind


def is_decide(meta_or_kind):
    """True for a session meta, or a kind, of a decision model."""
    return kind_of(meta_or_kind) == KIND


def is_report(meta_or_kind):
    """True for a session meta, or a kind, of a report model."""
    return kind_of(meta_or_kind) == REPORT


def is_model(meta_or_kind):
    """True for a session meta, or a kind, of a model with no ralphex runner: a decision model or a
    report model."""
    return is_decide(meta_or_kind) or is_report(meta_or_kind)


def command(kind, extra, cli_args):
    """(command, decisions) of a decide or report session, or None for any other kind.

    A start gives the command in extra['command']. A resume of a decide session has no such key: its
    command is the one of the session.json of restore_from, also its executor and runner_command. A
    report model has no resume.
    """
    if not is_model(kind):
        return None
    extra = extra or {}
    if is_report(kind):
        return keys_of(extra.get('command'), cli_args, 'the report model has no command',
                       empty=True), []
    if extra.get('command') is not None:
        return keys_of(extra['command'], cli_args, 'the decision model has no command'), []
    source = extra.get('restore_from')
    if not source:
        common.die('the decision model has no command')
    old = common.read_json(common.state_root() / 'sessions' / str(source) / 'session.json')
    found = keys_of(old, cli_args, f'cannot resume {source}: the state folder '
                                   f'{common.state_root()} has no decision model command of it')
    program = found['argv'][0]
    if not (os.path.exists(program) or shutil.which(program)):
        common.die(f'cannot resume {source}: its decision model {program} is gone')
    make_out_dir(old.get('job'))
    return found, []


def make_out_dir(job):
    """Make the result folder beside the job file of a decision (its `--add-dir`), when the job
    file is in the state folder."""
    if not isinstance(job, str) or not job:
        return
    folder = Path(os.path.abspath(job)).parent
    root = Path(os.path.abspath(common.state_root()))
    if root in folder.parents:
        common.make_dirs(folder / OUT_DIR)


def keys_of(record, cli_args, problem, empty=False):
    """The COMMAND_KEYS of a record; the command ends with problem when it has no argv. empty: an
    argument after the program may be empty."""
    argv = record.get('argv') if isinstance(record, dict) else None
    if not (isinstance(argv, list) and argv and argv[0]
            and all(isinstance(a, str) and (a or empty) for a in argv)):
        common.die(problem)
    found = {k: record[k] for k in COMMAND_KEYS if record.get(k) is not None}
    found.update(argv=list(argv), cli_args=list(record.get('cli_args') or cli_args or ()))
    return found


def prepare(extra):
    """The extra of a decide or report session: no command and no step, and no line for the chat
    from the session itself (a failed route sends its line from the driver, `decideroute`)."""
    out = {k: v for k, v in (extra or {}).items() if k not in DROPPED}
    out['wake'] = 'off'
    return out


def resume_skips(meta):
    """True when a resume skips the checks of a story run: a decide session has no work folder
    to check and no story step to record."""
    return is_decide(meta)


def pointer(flow, did):
    """The pointer of the decision, {} for none. A lost file comes back from the state mirror first:
    else the old record would count again. A file that is not valid counts as PENDING: the recovery
    then finds the new decision by its field `recovery`, and starts no second one."""
    path = common.flow_dir(flow) / 'decisions' / did / POINTER
    if not os.path.exists(path):  # it raises nothing, also with no access to the folder
        common.on_missing(common.flow_dir(flow))
        common.on_lost(path)
        if not os.path.exists(path):
            return {}
    data = common.read_json(path)
    if not isinstance(data, dict) or data.get('state') not in POINTER_STATES \
            or data['state'] == REPLACED and not isinstance(data.get('ref'), str):
        return {'state': PENDING}
    return data


def inactive(flow, did):
    """True when the record of the decision counts no more, also when it can be read again."""
    return pointer(flow, did).get('state') not in (None, OLD)


def resume_refusal(session, meta):
    """Why the model session `session` must not resume, else None. Nobody would read the result of
    the new model: its decision started a newer model, it ended, or its record is gone (a decision
    with a new one in its place: `inactive`). Or an old model question is still open, and it would
    block each question of the new model. A report session never resumes."""
    if is_report(meta):
        return ONE_START
    if not is_decide(meta):
        return None
    flow, _, did = str(meta.get('decision') or '').rpartition('.')
    if not flow:
        return None
    if inactive(flow, did):
        return 'the record of its decision was lost, and the driver replaces that decision'
    path = common.flow_dir(flow) / 'decisions' / did / 'decision.json'
    if not path.exists():  # a lost state folder or file: the mirror brings it back
        common.on_missing(common.flow_dir(flow))
        common.on_lost(path)
    rec = common.read_json(path)
    if not isinstance(rec, dict):
        return 'the record of its decision is gone'
    starts = rec.get('starts')
    newest = starts[-1].get('session') if starts else None
    older, seen = session, set()
    while older and older not in seen:  # the newest start itself, or a session that resumes it
        if older == newest:
            break
        seen.add(older)
        path = common.state_root() / 'sessions' / older / 'session.json'
        older = (common.read_json(path) or {}).get('restore_from')
    else:
        if newest:
            return f'its decision started a new model, session {newest}'
    if rec.get('abandoned') or rec.get('state') in ('asking', 'settled'):
        return 'its decision ended'
    if rec.get('stale_questions'):
        return 'an old question of its decision is open; resume it after the driver cancels it'
    return None


def orphan_view(meta):
    """The meta that `control.stop_orphan_runner` compares with a process command line.

    The target of a decide session (the decision id) is no word of its argv, but the path of
    its job file is. A meta with no job path stays as it is: the check then refuses the resume
    while such a process runs, and stops nothing.
    """
    if not is_decide(meta) or not meta.get('job'):
        return meta
    return dict(meta, target=str(meta['job']))


def error_of(out):
    """The error line that common.die printed at a launch, in one bounded line."""
    for line in reversed(out.getvalue().splitlines()):
        with contextlib.suppress(ValueError, TypeError, AttributeError):
            return common.one_line(json.loads(line).get('error'))[:DETAIL_CHARS]
    return 'the launch ended with no error line'

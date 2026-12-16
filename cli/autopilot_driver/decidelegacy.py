"""The job file of a decision that autopilot 2.2.1 started (the upgrade from the old plugin).

A 2.2.1 job names files of the old plugin: the skill text that the model reads first, and the
entry file of the driver in each command. When the upgrade removed them, no model can do the job.
The job of the CLI holds the rules itself and names the installed driver.

    stale(rec)        the job has the 2.2.1 form and names a file that is gone
    replaceable(...)  its last start is over, with no result to check
    rewrite_job(rec)  the same event as a job of the CLI, in the same `job.md`
    no_restart(meta)  why the watchdog restarts no lost session of a decision model

`decide.legacy_repair` uses the first three and starts the decision again. The watchdog writes no
job: it skips such a session, and `AP flow recover` or the next `decide.advance` repairs it.

Only the parts that the driver wrote count: the section "The Skill Text", which comes before the
event text, and the section "The Commands", which comes after it. So an event text that quotes an
old job never makes a job stale.

Layer: below `decide` and `watchdog`, above `decideroute`. It imports neither of the first two.
"""
import hashlib
import os
from pathlib import Path
import re

from . import common, decidejob, decidelaunch, decideroute, sessions

PROBLEM = 'legacy-job'  # the reason class of a start that the repair replaced
ENDED = 'its job named the old plugin, which is gone'  # the `last_error` of its lost session
SKIPPED = 'legacy job: AP flow recover'  # why the watchdog starts no such session again
UNTRUSTED = '\n## Untrusted Text\n'
COMMANDS = '\n## The Commands\n'
SKILL_RE = re.compile(r'\n## The Skill Text\n\nRead this file first, before the event text: '
                      r'`([^`\n]+)`')
DRIVER_RE = re.compile(r'^- `"[^"\n]+" "([^"\n]+)" ', re.MULTILINE)


def old_paths(text):
    """The files that a job of the 2.2.1 form names: the skill text and the driver. An empty list
    for a job of the CLI."""
    skill = SKILL_RE.search(text.partition(UNTRUSTED)[0])
    drivers = DRIVER_RE.findall(text.rpartition(COMMANDS)[2])
    if not skill or not drivers or not os.path.isabs(skill[1]):
        return []
    return [skill[1], *dict.fromkeys(drivers)]


def stale(rec):
    """True when `job.md` has the 2.2.1 form and one of its files is gone. rec: the record of the
    decision or the session.json of its model; both hold the path as `job`."""
    try:
        text = Path(rec['job']).read_text(encoding='utf-8')
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return not all(map(os.path.isfile, old_paths(text)))


def no_restart(meta):
    """Why the watchdog does not restart the lost session of a decision model, or None. A session
    of another kind gives None too."""
    if not decidelaunch.is_decide(meta):
        return None
    if stale(meta):
        return SKIPPED
    return 'a decision model restarts once' if meta.get('restore_from') else None


def replaceable(rec, meta, st):
    """True when the newest session of the last start (its session.json and state.json) is over and
    left nothing to check: it is lost, it never started, or it ended with no result. A live model
    and a model that the user stopped stay."""
    status = st.get('status')
    if status == 'stopped':
        return st.get('last_error') == ENDED  # a kill came right after the repair ended it
    if status in sessions.ENDED:
        return not has_result(rec)
    if status == 'starting' and not st.get('pid'):  # a resume whose supervisor registers soon
        return common.now() - (meta.get('created') or 0) >= sessions.REGISTER_WAIT_S
    return not common.session_active(st)


def result_path(rec):
    """The result file of the decision `rec`, as its job names it."""
    return Path(rec['job']).parent / decidelaunch.OUT_DIR / 'result.json'


def has_result(rec):
    """True when the old model left a result that the driver can check. It writes nothing."""
    try:
        result = decidejob.parse_result(decidejob.read_plain(result_path(rec)))
    except (OSError, decidejob.ResultError):
        return False
    return result['outcome'] != 'gave-up'


def rewrite_job(rec, repos):
    """Write the job of the decision `rec` again, from its record and its saved event text:
    (the new sha256, None), or (None, reason class) and the old file stays. repos: the folders
    whose runner configs hold the known secrets."""
    try:
        raw = decidejob.safe_job(rec, decideroute.event_text(rec), str(result_path(rec)),
                                 repos).encode('utf-8')
        common.atomic_write(Path(rec['job']), raw)
    except decidejob.JobError as exc:
        return None, exc.reason
    except OSError:
        return None, PROBLEM
    return hashlib.sha256(raw).hexdigest(), None

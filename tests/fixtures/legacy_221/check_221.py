"""The job check of the 2.2.1 watchdog, word for word.

commit: cc-stuff 05cea8310581043dd118ad640e8fe4732211f13c
source: autopilot/skills/autopilot/scripts/autopilot_driver/watchdogjob.py

`scripts/make_legacy_fixture.py` cut this text out of the commit. Do not edit it. The old
module took the two names below from its package. A test sets them (`load_check` in
tests/legacy_state.py).
"""
import os
from pathlib import Path
import re
import sys

common = None
plugin_version = None

JOB_PATHS = ('python', 'driver')


def home(root):
    """The folder of the watchdog in a state root."""
    return Path(root) / 'watchdog'


def run_lock(root):
    return home(root) / 'run.lock'


def owner(root):
    """(pid, start token) of the watchdog that runs, or None."""
    found = common.lock_owner(run_lock(root))
    return (found[1], found[3]) if found and not common.owner_gone(found[1], found[3]) else None


def console_python():
    """The Python of this process. Below pythonw.exe, which has no output: the python.exe."""
    path = Path(sys.executable)
    return str(path.with_name('python.exe')) if path.name.lower() == 'pythonw.exe' \
        else sys.executable


def version_key(text):
    """The sort key of a version: an unknown one is the oldest."""
    return [int(number) for number in re.findall(r'\d+', str(text or ''))[:3]]


def own_job():
    """The job record of this driver."""
    return {'python': console_python(), 'driver': str(common.SCRIPT), 'version': plugin_version()}


def read_job(root):
    """The job record of the last start, or None."""
    job = common.read_json(home(root) / 'job.json')
    return job if isinstance(job, dict) and all(isinstance(job.get(name), str)
                                                for name in JOB_PATHS) else None


def outdated(job):
    """True when a start must not use this job record: none, a path is gone, or the plugin is
    newer. The record of an equal or a newer plugin stays."""
    return job is None or not all(os.path.isfile(job[name]) for name in JOB_PATHS) \
        or version_key(job.get('version')) < version_key(plugin_version())


def needs_ensure(root):
    """True when `ensure` has work: no watchdog runs, or it must be another one."""
    return outdated(read_job(root)) or owner(root) is None


def save_job(root, job, method, refused=None):
    common.write_json(home(root) / 'job.json', {
        **{name: job.get(name) for name in (*JOB_PATHS, 'version')}, 'method': method,
        'refused': refused and refused[:300]})

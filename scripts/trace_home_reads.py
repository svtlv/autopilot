#!/usr/bin/env python3
"""Run the test suite under a trace and fail when a file below the real home folder is opened.

    python3 scripts/trace_home_reads.py [the arguments of scripts/run_tests.py]

With no argument, the suite runs with --all (the unit set and the integration set). Each argument
goes to scripts/run_tests.py unchanged; this script only sets the environment of that run.

How it works: the script makes a temporary folder with a `sitecustomize.py` and puts the folder
first in PYTHONPATH. Each Python process of the run (the test files, the driver, a fake runner that
runs Python) installs `sys.addaudithook` for the `open` event. The hook appends one JSON line to
the log file named by AUTOPILOT_TRACE_LOG: a `start` line for the process, and a `hit` line for each
open of a path below the real home (AUTOPILOT_TRACE_HOME), except the paths of EXCLUDED. The
`sitecustomize.py` chains to the `sitecustomize` that a venv or pyenv installs.

Limit: the trace sees only a child that keeps the hook. A child that runs with -I, -S or -E, with
a clean `env`, or with its own PYTHONPATH loses the hook, and its reads are not seen. The script
prints the count of processes that logged a start, so a run that traced no process fails.

The hook uses the standard library only and works on Python 3.9. It never raises into the process
that it watches.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUN_TESTS = ROOT / 'scripts' / 'run_tests.py'
LOG_VAR, HOME_VAR, SKIP_VAR = 'AUTOPILOT_TRACE_LOG', 'AUTOPILOT_TRACE_HOME', 'AUTOPILOT_TRACE_SKIP'
# The paths below the real home that are not reads of a test, each with its reason. The hook adds
# the first group by itself, for its own Python. The checkout and the trace folder come from
# SKIP_VAR. Keep this list as short as it can be.
EXCLUDED = (
    ('checkout', 'the code under test: a test reads its own files'),
    ('trace folder', 'holds the hook and the log, and is below the real home only when TMPDIR is'),
    ('sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix',
     'the Python install and its venv: modules, pyvenv.cfg, .pth files'),
    ('site.USER_SITE', 'the user site of Python (~/.local/lib, ~/Library/Python)'),
    ('sys.pycache_prefix', 'the bytecode cache of Python (the Apple Python: ~/Library/Caches)'),
)

HOOK = r'''
import json
import os
import sys
import threading

_LOG = os.environ.get('AUTOPILOT_TRACE_LOG')
_HOME = os.environ.get('AUTOPILOT_TRACE_HOME')


def _chain():
    """Run the next sitecustomize of sys.path, if there is one."""
    import importlib.machinery
    import importlib.util
    here = os.path.normcase(os.path.realpath(os.path.dirname(os.path.abspath(__file__))))
    names = [os.path.normcase(os.path.realpath(p or '.')) for p in sys.path]
    # Only the entries after this folder: a trace inside a trace (two hooks) must not chain in a loop.
    first = names.index(here) + 1 if here in names else 0
    rest = [p for p, n in zip(sys.path[first:], names[first:]) if n != here]
    try:
        spec = importlib.machinery.PathFinder.find_spec('sitecustomize', rest)
        if spec and spec.loader:
            spec.loader.exec_module(importlib.util.module_from_spec(spec))
    except Exception:  # a failing next sitecustomize must not stop the hook
        pass


def _norm(path):
    return os.path.normcase(path)


def _under(path, roots):
    return any(path == r or path.startswith(r + os.sep) for r in roots)


def _both(path):
    return {_norm(os.path.abspath(path)), _norm(os.path.realpath(path))}


def _roots():
    """The paths that are no reads of a test (EXCLUDED in scripts/trace_home_reads.py)."""
    found = {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix,
             getattr(sys, 'pycache_prefix', None)}
    try:
        import site
        found.add(site.getusersitepackages())
    except Exception:
        pass
    found.update(p for p in os.environ.get('AUTOPILOT_TRACE_SKIP', '').split(os.pathsep) if p)
    roots = set()
    for path in found:
        if path:
            roots |= _both(path)
    return roots


def _install():
    if not (_LOG and _HOME):
        return
    homes, skip = _both(_HOME), _roots()
    argv = list(getattr(sys, 'orig_argv', None) or sys.argv)
    state = threading.local()

    def write(record):
        record.update(pid=os.getpid(), argv=argv)
        fd = os.open(_LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, (json.dumps(record) + '\n').encode('utf-8', 'replace'))
        finally:
            os.close(fd)

    def hook(event, args):
        if event != 'open' or getattr(state, 'busy', False):
            return
        state.busy = True
        try:
            path = args[0]
            if path is None or isinstance(path, int):
                return
            text = os.fsdecode(path)
            plain = _norm(os.path.abspath(text))
            if not _under(plain, homes):
                return
            if any(_under(p, skip) for p in (plain, _norm(os.path.realpath(text)))):
                return
            mode = args[1] if len(args) > 1 and args[1] else 'flags=%s' % (args[2:3] or [''])[0]
            write({'kind': 'hit', 'path': text, 'mode': str(mode)})
        except Exception:
            pass
        finally:
            state.busy = False

    state.busy = True
    try:
        write({'kind': 'start'})
    except Exception:
        return
    finally:
        state.busy = False
    sys.addaudithook(hook)


_chain()
_install()
'''


def install(folder, log, home, skip=()):
    """Write the sitecustomize of the hook into `folder`. Return the environment that it needs."""
    folder = Path(folder)
    (folder / 'sitecustomize.py').write_text(HOOK, encoding='utf-8')
    path = os.pathsep.join(filter(None, [str(folder), os.environ.get('PYTHONPATH', '')]))
    return {'PYTHONPATH': path, LOG_VAR: str(log), HOME_VAR: str(home),
            SKIP_VAR: os.pathsep.join(map(str, [ROOT, folder, *skip]))}


def read_log(log):
    """The count of processes that started, and the hits (path, mode, argv), each one once."""
    starts, hits = set(), {}
    if Path(log).is_file():
        for line in Path(log).read_text(encoding='utf-8', errors='replace').splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue  # a torn line of a killed process
            if record.get('kind') == 'start':
                starts.add(record.get('pid'))
            elif record.get('kind') == 'hit':
                key = (record['path'], record['mode'], ' '.join(record.get('argv', ())))
                hits[key] = None
    return len(starts), list(hits)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not any(a in args for a in ('--all', '--integration', '-h', '--help')):
        args.append('--all')
    folder = Path(tempfile.mkdtemp(prefix='ap-trace-'))
    try:
        log = folder / 'trace.log'
        env = dict(os.environ, **install(folder, log, Path.home()))
        code = subprocess.run([sys.executable, str(RUN_TESTS)] + args, env=env).returncode
        count, hits = read_log(log)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    print(f'\ntrace: {count} processes logged a start, {len(hits)} reads below the real home')
    for path, mode, command in hits:
        print(f'  HIT {path} (mode {mode}) by: {command[:300]}')
    if hits:
        return 1
    if not count:
        print('trace: no process loaded the hook, so the run proves nothing')
        return 1
    return code


if __name__ == '__main__':
    sys.stdout.reconfigure(errors='backslashreplace')
    sys.exit(main())

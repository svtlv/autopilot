#!/usr/bin/env python3
"""Run the test files in parallel, each one in its own process with its own temporary folder.

    python3 scripts/run_tests.py [--integration | --all] [--jobs N] [--by-class] [--retries N]
                                [--shard K/N] [--tests DIR]

The plain command runs the unit files only: each file that is not in INTEGRATION. --integration
runs only the INTEGRATION files and --all runs every file (the CI command).

The unit run must stay fast. So it fails when a unit file starts more than UNIT_PROCESSES processes,
and it tells what to do. The number does not depend on the load of the computer, as a time does.

--shard K/N runs part K of N: every Nth test of each file. The N parts together run each test once,
so N machines share the work of a slow system. The tests of one file take about the same time, so
the parts do too, with no record of the test times.

It prints the result of each attempt, the logs of failed attempts and the totals of the first run.
With --retries, it reruns failed tests. If a process cannot identify them, it reruns that job.
The exit code is 0 if no failures remain.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import NamedTuple
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
MAX_JOBS = 6  # files at a time: a run with integration files, whose processes make more load
UNIT_MAX_JOBS = 8  # files at a time: the unit run
UNIT_PROCESSES = 200  # the processes that the tests of one unit file can start
LIMIT_S = 20 * 60  # a file that hangs fails with its log, before the CI job ends with no log
# The lines of a good file that the run shows: which host CLIs a test used or skipped
# (tests/test_plugin_marketplace.py). The log of a good file is not shown otherwise.
SHOWN_LINE = re.compile(r'HOST \w+: (?:ran|skipped[^\n]*)')
# The test files (stems) that start real processes (a supervisor, a runner or a fake CLI) and wait
# for them, kill or restart them, run end to end, or make many real Git repositories. They are slow
# on a weak machine: the plain run skips them and CI runs them (--all). Add a new such file here.
INTEGRATION = (
    'test_autopilot',  # the fake runner under a real supervisor, real driver processes
    'test_autopilot_account',  # real driver processes with the fake runner
    'test_autopilot_backlog',  # real driver processes, a bare remote and real publish commits
    # two real supervisors, each with a fake runner that calls the real command `autopilot-bus`
    'test_autopilot_bus_agents',
    # a real shell and a real Python for each call of the chat hook
    'test_autopilot_bus_hook',
    # two SIMPLE flows from start to end, three times: real conductors and supervisors, Git, a fake
    # runner and a fake gh
    'test_autopilot_bus_scenario',
    # a real Git repository, a bare remote and worktrees for each test, and one real `flow cleanup`
    'test_autopilot_cleanwatch',
    # real Git repositories and a bare remote, real supervisors, decision sessions and commands
    'test_autopilot_conductor_end_git',
    'test_autopilot_conductor_kill',  # kills real conductors, then the watchdog pass restarts them
    # a real Git repository, a bare remote and the worktrees of a story and of the epic for each test
    'test_autopilot_conductor_resume',
    'test_autopilot_conductor_simple_kill',  # starts real conductors and kills them
    # a real Git repository, a bare remote and worktrees for each test, and killed driver processes
    'test_autopilot_creation',
    'test_autopilot_decision_kill',  # starts real supervisors and kills them
    'test_autopilot_designmove',  # a real Git repository for each test
    # an epic from a task to its pull request: a real conductor, fake runner, bare remote, fake gh
    'test_autopilot_epic_scenario',
    # a real Git repository and a bare remote for each test, and a real process of the end pass
    'test_autopilot_end_pass',
    'test_autopilot_epic_sync',  # a real Git repository, a bare remote and an epic worktree for each test
    # a real Git repository, a bare remote and an epic worktree for each test
    'test_autopilot_flow_end',
    # a real Git repository, a bare remote and worktrees for each test, and clones of the remote
    'test_autopilot_flowclean',
    'test_autopilot_flow_resume_proc',  # real supervisors and a fake runner: a pause and a stop
    'test_autopilot_flowcmd',  # the fake runner and live sessions: flow stop, the inline loop
    'test_autopilot_flowwatch',  # a lease that threads renew and processes that wait for it
    # a real supervisor and runner with fake agents that hang: it waits until they are ended
    'test_autopilot_hang_proc',
    'test_autopilot_kill',  # kills supervisors and runners at work, then recovers them
    'test_autopilot_launch',  # starts real supervisors and waits for them
    'test_autopilot_rebuild_flow',  # real Git repositories, a bare remote and real supervisors
    'test_autopilot_busside',  # real Git repositories and worktrees, and one real shim
    'test_autopilot_side_clean',  # real Git repositories and worktrees for each test
    'test_autopilot_side_scenario',  # four work places: real Git repositories and worktrees
    # a real Git repository, a bare remote and worktrees for each test, and clones of the remote
    'test_autopilot_mergeproof',
    'test_autopilot_openmerge',  # a real Git repository, a bare remote and worktrees for each test
    'test_autopilot_mirror',  # a real supervisor and a fake runner while the state folder goes
    # five whole flows of the recovery: real supervisors, a real conductor, Git and a fake gh
    'test_autopilot_recovery_flows',
    # an epic flow and a SIMPLE flow at the same time, from their tasks to one group report: two real
    # conductors, Git, a bare remote, a fake runner, fake models and a fake gh
    'test_autopilot_relay_scenario',
    'test_autopilot_report_ends',  # a real Git repository and a bare remote for each test
    # whole flows to their report: a real conductor and supervisors, Git, a fake runner and a fake gh
    'test_autopilot_report_flow',
    # real supervisors with a fake `claude`, which they run, stop and end at a time limit
    'test_autopilot_report_launch',
    'test_autopilot_resume',  # restarts real sessions with a fake runner
    'test_autopilot_resume_kill',  # kills a supervisor, then resumes its session
    # end to end with real Git, a fake runner and a fake gh, like test_autopilot_epic_scenario
    'test_autopilot_simple_scenario',
    # real driver processes with fake CLIs: `setup repo`, then `flow start` and a decision start
    'test_autopilot_setup_flow',
    'test_autopilot_standalone',  # a copy of cli/ alone: a real run, a decision job and a conductor
    'test_autopilot_steps',  # many real Git repositories, worktrees and merges
    'test_autopilot_termflow',  # a terminal beside a real conductor, with Git, runner and fake gh
    # continues the flows of the 2.2.1 fixture: a real conductor and supervisors, the fake runner
    'test_autopilot_upgrade',
    # repairs the pending decision of the same fixture: driver processes, then a real supervisor
    # with the fake decision model
    'test_autopilot_upgrade_decision',
    'test_autopilot_wake',  # real driver processes that are killed at a wake
    'test_autopilot_watchdog_kill',  # a killed supervisor, then a real watchdog check
    'test_autopilot_wrapper',  # runs the generated wrappers with a fake agrouter CLI
    'test_install_scripts',  # builds the release, then runs the install scripts and the installed launcher
    # runs each command of the plugin contract against the CLI: a real Git repository, a real
    # `--version` process and the short waits of `flow next`
    'test_plugin_contract',
    # starts the real `claude` and `codex` CLIs: installs and updates the plugin from Git fixtures
    'test_plugin_marketplace',
    # builds and installs the release, then runs the installed CLI: a setup and a terminal flow
    # with real processes, a bare remote, a fake runner and a fake gh
    'test_release_end_to_end',
    # each of these files starts more processes than UNIT_PROCESSES, mostly real Git: many of them
    # make a real repository for each test
    'test_autopilot_answer_wait',
    'test_autopilot_change_run',
    'test_autopilot_conductor',
    'test_autopilot_conductor_end',
    'test_autopilot_conductor_epic',
    'test_autopilot_conductor_fail',
    'test_autopilot_conductor_fix',
    'test_autopilot_conductor_prompt',
    'test_autopilot_conductor_simple',
    'test_autopilot_conductor_stop',
    'test_autopilot_conductor_story',
    'test_autopilot_decision',
    'test_autopilot_decision_ends',
    'test_autopilot_decision_read',
    'test_autopilot_finalpr',
    'test_autopilot_flow_pause',
    'test_autopilot_flow_resume',
    'test_autopilot_publish_retry',
    'test_autopilot_question_explain',
    'test_autopilot_recover',
    'test_autopilot_report',
    'test_autopilot_setup_cmd',
    'test_autopilot_side',
    'test_autopilot_side_place',
    'test_autopilot_side_views',
    'test_autopilot_simple_decide',
    'test_autopilot_termlease',
    'test_autopilot_termwatch',
    'test_autopilot_upgrade_watchdog',
    'test_autopilot_waits',
    'test_autopilot_wake_e2e',
    # real processes with time limits: the classes RunTests and Hook are in ALONE
    'test_run_tests',
    'test_plugin_calls_cli',
    'test_autopilot_v2',  # real supervisors: the test waits for them
)
# The files (stems) whose tests take much longer than those of all other files: the number of
# processes that share the tests of each one.
SPLIT = {'test_autopilot_kill': 4, 'test_autopilot_conductor_epic': 2}
# the test classes (module.Class) that run after all other tests, one at a time
ALONE = (
    # a child process must print its line within 3 s: on a busy machine Python can start later
    'test_run_tests.RunTests',
    # the finder gives `--version` of the real CLI 4 s: on a busy machine the hook prints nothing
    'test_plugin_calls_cli.Hook',
    # the supervisor answers a prompt itself after 3 x the runtime wait: on a very busy machine the
    # conductor comes later, and the decision that the test counts never starts
    'test_autopilot_epic_scenario.OneStorySpendsItsStarts',
    # the probe gives its three child processes a short time to report: on a busy machine one of
    # them comes too late, and the report does not list it
    'test_autopilot_launch.ProbeRealProcess',
    # a pass of the report line waits 2 s for a lock that the test holds: on a busy machine the hold
    # is longer, and the pass gives up
    'test_autopilot_reportline.Together',
    # the test of the time limit gives the model 2 s and then waits for its end: on a busy machine
    # the model does not report its start in time
    'test_autopilot_decision_kill.Runs',
)


class Job(NamedTuple):
    """One child process: a test file, only these classes of it (default: all), without those."""
    name: str
    file: Path
    only: tuple = ()
    skip: tuple = ()
    selected: tuple = ()
    shard: tuple = ()  # (K, N): part K of N, from 1


class Outcome(NamedTuple):
    """What a child did. summary is None when the child wrote none."""
    job: Job
    ok: bool
    summary: dict
    log: str
    seconds: float


def class_name(test):
    return f'{type(test).__module__}.{type(test).__qualname__}'


def flat(suite):
    """Each test of a suite, in its order."""
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flat(test)
        else:
            yield test


def shard_of(text):
    """K/N as (K, N)."""
    try:
        part, parts = map(int, text.split('/'))
    except ValueError:
        part, parts = 0, 0
    if not 1 <= part <= parts:
        raise argparse.ArgumentTypeError(f'{text!r} is not K/N with K from 1 to N')
    return part, parts


def in_shard(tests, name, shard):
    """The tests of the file `name` in this part. The file name moves the first test, so the files
    with few tests do not all go to the first parts."""
    part, parts = shard
    first = zlib.crc32(name.encode('utf-8'))
    return [test for at, test in enumerate(tests, first) if at % parts == part - 1]


def child(file, summary, only, skip, show, selected, shard=()):
    """Run the tests of one file, or show only its classes, and write the summary; the exit code."""
    sys.path[0] = os.getcwd()  # as `python -m unittest` has it
    loader = unittest.TestLoader()
    found = loader.discover(str(file.parent), pattern=file.name)
    tests = [t for t in flat(found)
             if class_name(t) not in skip and (not only or class_name(t) in only)
             and (not selected or t.id() in selected)]
    known = bool(tests)
    if shard and not selected:  # a retry names its tests
        tests = in_shard(tests, file.name, shard)
    if show:
        ok = not loader.errors
        if not ok:
            print('\n'.join(loader.errors))
        data = {'classes': list(dict.fromkeys(map(class_name, tests)))}
    else:
        ids = {test.id() for test in tests}
        started = []  # one entry for each process that a test starts
        sys.addaudithook(lambda event, _: event == 'subprocess.Popen' and started.append(1))
        runner = unittest.TextTestRunner(verbosity=2,
                                         warnings=None if sys.warnoptions else 'default')
        result = runner.run(unittest.TestSuite(tests))
        ok = result.wasSuccessful()
        if only and not known:
            ok = False
            print(f'no test of {file.name} is in: {", ".join(only)}')
        missing = selected - ids
        if missing:
            ok = False
            print(f'missing tests in {file.name}: {", ".join(sorted(missing))}')
        failed = [test for test, _ in result.failures + result.errors] + result.unexpectedSuccesses
        # A subtest failure needs a retry of its parent test.
        failed_ids = {getattr(test, 'test_case', test).id() for test in failed}
        can_select = not (loader.errors or missing) and failed_ids <= ids
        data = {'tests': result.testsRun, 'started': len(started),
                'skipped': [[test.id(), reason] for test, reason in result.skipped],
                'failed_tests': sorted(failed_ids) if can_select else []}
    summary.write_text(json.dumps({'ok': ok, **data}), encoding='utf-8')
    return 0 if ok else 1


def run(job, folder, show=False):
    """Run one child to its end. folder: a new short path, for its temporary files."""
    folder.mkdir()
    log, summary = folder.with_suffix('.log'), folder.with_suffix('.json')
    argv = [sys.executable, str(Path(__file__).resolve()), '--child', str(job.file),
            '--summary', str(summary)]
    argv += [f'--only={name}' for name in job.only] + [f'--skip={name}' for name in job.skip]
    if job.shard:
        argv += ['--shard', '{}/{}'.format(*job.shard)]
    if job.selected:
        selection = folder.with_suffix('.selection.json')
        selection.write_text(json.dumps(job.selected), encoding='utf-8')
        argv += ['--selection', str(selection)]
    temp = str(folder)
    start = time.monotonic()
    with log.open('wb') as out:
        try:
            code = subprocess.run(argv + (['--show'] if show else []), stdin=subprocess.DEVNULL,
                                  stdout=out, stderr=subprocess.STDOUT, timeout=LIMIT_S,
                                  env=dict(os.environ, TMPDIR=temp, TEMP=temp, TMP=temp)).returncode
        except subprocess.TimeoutExpired:
            code = f'none, it ran longer than {LIMIT_S} s'
    seconds = time.monotonic() - start
    shutil.rmtree(folder, ignore_errors=True)
    text = log.read_text(encoding='utf-8', errors='replace')
    try:
        data = json.loads(summary.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = None
        text += f'\n{job.name}: the process wrote no summary (exit code {code})\n'
    return Outcome(job, bool(data and data['ok'] and code == 0), data, text, seconds)


class Run:
    """The jobs of one test run and what it found."""

    def __init__(self, tests, jobs, root, mode='unit', retries=0, shard=()):
        self.mode = mode
        self.files = [f for f in sorted(tests.glob('test_*.py'))
                      if mode == 'all' or (f.stem in INTEGRATION) == (mode == 'integration')]
        self.jobs, self.root = jobs, root
        self.count = 0  # the folders that this run made
        self.done = []
        self.failed = []
        self.retries = retries
        self.shard = shard

    def folder(self):
        self.count += 1
        return self.root / str(self.count)

    def parallel(self, jobs, show=False):
        """The outcome of each job, as soon as it ends."""
        with ThreadPoolExecutor(self.jobs) as pool:
            waiting = [pool.submit(run, job, self.folder(), show) for job in jobs]
            try:
                for future in as_completed(waiting):
                    yield future.result()
            except BaseException:  # Ctrl-C: the files that did not start yet do not start
                pool.shutdown(wait=False, cancel_futures=True)
                raise

    def in_budget(self, outcome):
        """The outcome; in the unit run, a failure when the file starts too many processes."""
        started = (outcome.summary or {}).get('started', 0)
        # Windows needs other processes for the same work, so its number says nothing
        if self.mode != 'unit' or os.name == 'nt' or started <= UNIT_PROCESSES:
            return outcome
        return outcome._replace(ok=False, log=outcome.log + (
            f'\n{outcome.job.name} started {started} processes. A unit file can start '
            f'{UNIT_PROCESSES}.\nStart fewer processes (fake Git or the CLI), or add the file to '
            'INTEGRATION in scripts/run_tests.py with the reason.\n'))

    def report(self, outcome, attempt):
        name = outcome.job.name
        if attempt == 1:
            self.done.append(outcome)
        else:
            name += f' (attempt {attempt} of {self.retries + 1})'
        data = outcome.summary or {}
        skips = len(data.get('skipped', ()))
        print(f"{'ok' if outcome.ok else 'FAILED':6}  {name:50} "
              f"{data.get('tests', 0):5} tests  {skips:3} skipped  {outcome.seconds:7.1f} s")
        if outcome.ok:
            for line in SHOWN_LINE.findall(outcome.log):
                print(f'        {line}')
        if not outcome.ok:
            print(f'----- log of {name} -----\n{outcome.log.rstrip()}\n'
                  f'----- end of {name} -----')
        sys.stdout.flush()

    def run_jobs(self, jobs, *, show=False, alone=False):
        """Run the jobs, then retry their failures. Return the results of class discovery."""
        discovered = []
        for attempt in range(1, self.retries + 2):
            failed = []
            outcomes = ((run(job, self.folder()) for job in jobs) if alone
                        else self.parallel(jobs, show=show))
            for outcome in outcomes:
                if show and outcome.ok:
                    discovered.append(outcome)
                else:
                    outcome = self.in_budget(outcome)
                    self.report(outcome, attempt)
                if not outcome.ok:
                    failed.append(outcome)
            if not failed:
                break
            jobs = []
            for outcome in failed:
                selected = (outcome.summary or {}).get('failed_tests') or outcome.job.selected
                jobs.append(outcome.job._replace(selected=tuple(selected)))
        self.failed.extend(outcome.job.name for outcome in failed)
        return discovered

    def alone(self, file):
        """The classes of a file that run alone."""
        return tuple(name for name in ALONE if name.split('.')[0] == file.stem)

    def class_jobs(self, jobs):
        """One job for each class of these file jobs."""
        for outcome in self.run_jobs(jobs, show=True):
            for name in outcome.summary['classes']:
                short = name.rsplit('.', 1)[-1]
                yield Job(f'{outcome.job.file.name} {short}', outcome.job.file, only=(name,),
                          shard=self.shard)

    def file_jobs(self, file):
        """One job for a file, or one for each process of a SPLIT file: a part of this part."""
        processes = SPLIT.get(file.stem, 1)
        part, parts = self.shard or (1, 1)
        for at in range(processes):
            name = f'{file.name} ({at + 1} of {processes})' if processes > 1 else file.name
            shard = (part + parts * at, parts * processes) if processes > 1 else self.shard
            yield Job(name, file, skip=self.alone(file), shard=shard)

    def all(self, by_class):
        # the slow and large files start first, so none of them runs on when all others are done
        files = sorted(self.files, key=lambda f: (f.stem in SPLIT, f.stem in INTEGRATION,
                                                  f.stat().st_size), reverse=True)
        if by_class:
            jobs = list(self.class_jobs([Job(f.name, f, skip=self.alone(f), shard=self.shard)
                                         for f in files]))
        else:
            jobs = [job for f in files for job in self.file_jobs(f)]
        self.run_jobs(jobs)
        self.run_jobs([Job(f'{name} (alone)', file, only=(name,), shard=self.shard)
                       for file in self.files for name in self.alone(file)], alone=True)

    def totals(self, seconds):
        """Print the totals, the skipped tests and the failed jobs; the exit code."""
        data = [outcome.summary or {} for outcome in self.done]
        skipped = sorted(pair for d in data for pair in d.get('skipped', ()))
        part = ' part {}/{}'.format(*self.shard) if self.shard else ''
        print(f"\nRan {sum(d.get('tests', 0) for d in data)} tests in {len(self.files)} files "
              f'({self.mode}{part}): {len(skipped)} skipped, {len(self.failed)} failed runs, {seconds:.1f} s')
        for test, reason in skipped:
            print(f'  skipped {test}: {reason}')
        for name in self.failed:
            print(f'  FAILED  {name}')
        return 1 if self.failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='Run the test files in parallel.')
    parser.add_argument('--jobs', type=int,
                        help=f'files at a time (default: the CPU count, {UNIT_MAX_JOBS} at most in '
                             f'the unit run and {MAX_JOBS} at most in the other runs)')
    parser.add_argument('--by-class', action='store_true',
                        help='run each test class in its own process')
    parser.add_argument('--retries', type=int, default=0, metavar='N',
                        help='retry failed tests up to N times (default: 0)')
    parser.add_argument('--shard', type=shard_of, default=(), metavar='K/N',
                        help='run part K of N: every Nth test of each file')
    sets = parser.add_mutually_exclusive_group()
    sets.add_argument('--integration', action='store_true',
                      help='run only the integration files (INTEGRATION)')
    sets.add_argument('--all', action='store_true',
                      help='run every file, unit and integration (the CI command)')
    parser.add_argument('--tests', type=Path, default=ROOT / 'tests', metavar='DIR',
                        help='the folder of the test files')
    for name in ('--child', '--summary', '--selection'):  # this script starts itself with these
        parser.add_argument(name, type=Path, help=argparse.SUPPRESS)
    for name in ('--only', '--skip'):
        parser.add_argument(name, action='append', default=[], help=argparse.SUPPRESS)
    parser.add_argument('--show', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.retries < 0:
        parser.error('--retries must be zero or greater')
    if args.child:
        selected = set()
        if args.selection:
            selected = set(json.loads(args.selection.read_text(encoding='utf-8')))
        return child(args.child, args.summary, args.only, args.skip, args.show, selected,
                     args.shard)
    start, root = time.monotonic(), Path(tempfile.mkdtemp(prefix='ap'))
    try:
        mode = 'all' if args.all else 'integration' if args.integration else 'unit'
        most = UNIT_MAX_JOBS if mode == 'unit' else MAX_JOBS
        jobs = min(os.cpu_count() or 1, most) if args.jobs is None else max(args.jobs, 1)
        tests = Run(args.tests.resolve(), jobs, root, mode, retries=args.retries,
                    shard=args.shard)
        if not tests.files:
            print(f'no {mode} test files in {args.tests}')
            return 1
        tests.all(args.by_class)
        return tests.totals(time.monotonic() - start)
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == '__main__':
    sys.stdout.reconfigure(errors='backslashreplace')  # a log can hold what the console cannot show
    sys.exit(main())

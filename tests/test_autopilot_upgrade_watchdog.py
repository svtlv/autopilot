"""One watchdog for the 2.2.1 plugin and the CLI (the job record of watchdogjob.py).

A chat can still run the 2.2.1 plugin while the CLI runs, on one state folder. Both start the
watchdog from the same `watchdog/job.json`. The CLI replaces a job of the plugin once, and the
plugin keeps the job of the CLI. The plugin side is the real job check of 2.2.1 (`check_221.py` of
the fixture), and the first job record is the one of the fixture.

`JobCase` has the fakes: no test here calls a job manager or starts or ends a process.
"""
import os
from pathlib import Path
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import common, watchdogjob  # noqa: E402
import legacy_state  # noqa: E402
import test_autopilot_watchdog_job as jobtests  # noqa: E402  (a module import: no test runs twice)

METHODS = {'darwin': 'launchd', 'linux': 'systemd', 'windows': 'schtasks'}


class UpgradeCase(jobtests.JobCase):
    """The state folder of the fixture, the CLI 1.0.0 and the real check of 2.2.1."""

    def setUp(self):
        super().setUp()
        self.legacy = legacy_state.restore(self.dir / 'live')
        self.root = self.legacy.state
        os.environ['AUTOPILOT_STATE_DIR'] = str(self.root)  # patch.dict of JobCase puts it back
        self.version.return_value = '1.0.0'
        self.path = watchdogjob.home(self.root) / 'job.json'
        self.first = common.read_json(self.path)
        self.check = legacy_state.load_check(types.SimpleNamespace(
            read_json=common.read_json, write_json=common.write_json,
            lock_owner=common.lock_owner, owner_gone=common.owner_gone,
            SCRIPT=self.first['driver']))

    def old_plugin(self):
        """The 2.2.1 plugin is there, with the job and the live watchdog that it started."""
        driver = Path(self.first['driver'])
        driver.parent.mkdir(parents=True, exist_ok=True)
        driver.touch()
        common.write_json(self.path, self.first)
        self.running()
        self.calls.clear()
        self.killed.clear()

    def each_system(self):
        """Each system with a job manager, with a new job of 2.2.1 that runs."""
        for system in METHODS:
            with self.subTest(system):
                self.on(system)
                self.old_plugin()
                yield system

    def old_call(self):
        """What a session start of 2.2.1 does to the job record, with its own functions: True when
        it starts a watchdog."""
        check = self.check
        if not check.needs_ensure(self.root):
            return False
        job = check.read_job(self.root)
        check.save_job(self.root, check.own_job() if check.outdated(job) else job, 'launchd')
        self.running()
        return True

    def new_call(self):
        return watchdogjob.ensure(self.root)

    def started(self):
        """The number of the watchdogs that the CLI started."""
        self.assertEqual(self.processes, [])  # none with no job
        return sum(word in jobtests.STARTS for word in self.words())

    def stays(self, calls=10):
        """The two sides call in turn and nobody starts a watchdog or changes the job record."""
        before, count = self.path.read_bytes(), self.started()
        for _ in range(calls):
            self.assertFalse(self.old_call())
            self.assertEqual(self.new_call(), watchdogjob.RUNS)
        self.assertEqual((self.path.read_bytes(), self.started()), (before, count))


class OneWatchdog(UpgradeCase):

    def test_the_first_call_of_the_cli_replaces_the_job_of_221_once(self):
        for system in self.each_system():
            self.assertFalse(self.old_call())  # the plugin has nothing to do
            self.assertEqual(self.new_call(), METHODS[system])
            self.assertEqual(common.read_json(self.path), {
                'python': self.python, 'driver': str(common.SCRIPT), 'version': '2.2.1',
                'cli': '1.0.0', 'method': METHODS[system], 'refused': None})
            # the old watchdog ended first: its job manager or, on Windows, a signal ended it
            words = self.words()
            if system == 'windows':
                self.assertEqual([pid for pid, _ in self.killed], [os.getpid()])
            else:
                self.assertIn(words[0], jobtests.ENDS)
            self.assertEqual(self.started(), 1)
            self.stays()

    def test_the_job_of_a_plugin_that_is_gone_is_replaced(self):
        self.assertFalse(self.legacy.old_plugin.exists())  # the fixture as it is: nothing runs
        self.assertEqual(self.new_call(), 'launchd')
        self.assertEqual((self.job()['driver'], self.started()), (str(common.SCRIPT), 1))
        self.stays()
        # the path alone is a reason too: a job of this version with no driver
        self.record(driver=str(self.dir / 'gone.py'))
        self.assertEqual(self.new_call(), 'launchd')
        self.assertEqual((self.job()['driver'], self.started()), (str(common.SCRIPT), 2))

    def test_a_restart_by_221_costs_one_more_replace(self):
        """The 2.2.1 plugin starts a dead watchdog of the CLI again and drops the key `cli`. The
        CLI then replaces the job once more. It needs a dead watchdog, so it is no loop."""
        for system in self.each_system():
            self.new_call()
            self.happens('kill')  # the watchdog of the CLI is dead
            self.assertTrue(self.old_call())
            job = self.job()
            self.assertEqual((job['driver'], job['version'], 'cli' in job),
                             (str(common.SCRIPT), '2.2.1', False))
            self.assertEqual(self.new_call(), METHODS[system])
            self.assertEqual((self.job()['cli'], self.started()), ('1.0.0', 2))
            self.stays()


class LaterCli(UpgradeCase):

    def test_cli_101_replaces_the_job_of_100_once_and_100_keeps_it(self):
        for system in self.each_system():
            self.version.return_value = '1.0.0'
            self.new_call()
            self.version.return_value = '1.0.1'
            self.assertEqual(self.new_call(), METHODS[system])
            job = self.job()
            self.assertEqual((job['version'], job['cli'], self.started()), ('2.2.1', '1.0.1', 2))
            self.stays()
            self.version.return_value = '1.0.0'  # a chat that still runs the older CLI
            self.stays()

    def test_an_older_cli_starts_the_dead_watchdog_of_a_newer_one_with_its_record(self):
        self.record(cli='1.0.1')
        self.assertEqual(self.new_call(), 'launchd')
        job = self.job()
        self.assertEqual((job['driver'], job['version'], job['cli']),
                         (self.old['driver'], '2.2.1', '1.0.1'))

    def test_a_start_that_gives_no_watchdog_keeps_the_record_of_a_newer_cli(self):
        self.record(cli='1.0.1')
        self.version.return_value = '1.0.0'
        self.starts = {'run'}  # the job manager starts nothing: only the detached start does
        self.assertEqual(self.new_call(), watchdogjob.DETACHED)
        job = self.job()
        self.assertEqual((job['driver'], job['version'], job['cli']),
                         (self.old['driver'], '2.2.1', '1.0.1'))


if __name__ == '__main__':
    unittest.main()

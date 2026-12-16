"""The Homebrew install test of the release pipeline: a real `brew install --cask` on macOS in CI.

The real test runs only in the `homebrew` job of `.github/workflows/release.yml`
(`AUTOPILOT_HOMEBREW_TEST=1` on a GitHub macOS runner with `brew`). On a developer machine and in
the normal CI test run it skips, and `should_run` decides that. The unit tests of `should_run` run
on every system.

This file does not import `autopilot_fence`: `brew` keeps its own environment. The calls of
`autopilot` run in a new `mkdtemp` folder with the isolation environment of the smoke run. Each
folder that the test makes goes away at the end, and so do the cask and the tap of the test.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import build_release  # noqa: E402

TAP = 'local/autopilot-test'
CASK = TAP + '/autopilot'
SYSTEM_PATH = ('/usr/bin', '/bin', '/usr/sbin', '/sbin')
BREW_TIMEOUT_S = 1800
RUN_TIMEOUT_S = 120
BREW_ENV = {'HOMEBREW_NO_AUTO_UPDATE': '1', 'HOMEBREW_NO_ANALYTICS': '1',
            'HOMEBREW_NO_INSTALL_CLEANUP': '1', 'HOMEBREW_NO_ENV_HINTS': '1'}


def should_run(env, platform, which):
    """True only for the Homebrew job of the release workflow: in GitHub Actions, with the switch on,
    on macOS, with `brew` on the path. `which` is a function like `shutil.which`."""
    return (env.get('GITHUB_ACTIONS') == 'true' and env.get('AUTOPILOT_HOMEBREW_TEST') == '1'
            and platform == 'darwin' and bool(which('brew')))


def brew(*args, check=True):
    """Run `brew` with its own environment (plus quiet switches). The finished process."""
    env = dict(os.environ, **BREW_ENV)
    done = subprocess.run(['brew', *args], env=env, capture_output=True, text=True,
                          timeout=BREW_TIMEOUT_S)
    if check and done.returncode != 0:
        raise AssertionError(f'brew {" ".join(args)} gave exit {done.returncode}\n'
                             f'{done.stdout}\n{done.stderr}')
    return done


def git(folder, *args):
    subprocess.run(['git', '-c', 'user.name=autopilot-test', '-c', 'user.email=test@example.invalid',
                    '-c', 'commit.gpgsign=false', *args], cwd=str(folder), check=True,
                   capture_output=True, text=True, timeout=RUN_TIMEOUT_S)


class ShouldRun(unittest.TestCase):
    ON = {'GITHUB_ACTIONS': 'true', 'AUTOPILOT_HOMEBREW_TEST': '1'}

    @staticmethod
    def found(name):
        return '/opt/homebrew/bin/' + name

    @staticmethod
    def missing(name):
        return None

    def test_all_conditions_on(self):
        self.assertTrue(should_run(self.ON, 'darwin', self.found))

    def test_each_condition_off_in_turn(self):
        self.assertFalse(should_run({**self.ON, 'GITHUB_ACTIONS': 'false'}, 'darwin', self.found))
        self.assertFalse(should_run({'AUTOPILOT_HOMEBREW_TEST': '1'}, 'darwin', self.found))
        self.assertFalse(should_run({**self.ON, 'AUTOPILOT_HOMEBREW_TEST': '0'}, 'darwin', self.found))
        self.assertFalse(should_run({'GITHUB_ACTIONS': 'true'}, 'darwin', self.found))
        self.assertFalse(should_run(self.ON, 'linux', self.found))
        self.assertFalse(should_run(self.ON, 'win32', self.found))
        self.assertFalse(should_run(self.ON, 'darwin', self.missing))

    def test_an_empty_environment_never_runs(self):
        self.assertFalse(should_run({}, 'darwin', self.found))

    def test_it_asks_for_brew(self):
        asked = []
        should_run(self.ON, 'darwin', lambda name: asked.append(name))
        self.assertEqual(asked, ['brew'])


@unittest.skipUnless(should_run(os.environ, sys.platform, shutil.which),
                     'the Homebrew install test runs only in the homebrew job of release.yml')
class HomebrewInstall(unittest.TestCase):
    """The real install of the cask from a local tap with `file://` archives."""

    def cleanup(self, folder):
        brew('uninstall', '--cask', '--force', CASK, check=False)
        brew('untap', TAP, check=False)
        shutil.rmtree(folder, ignore_errors=True)  # only the folder that this test made

    def test_install_link_version_doctor_and_python(self):
        folder = Path(tempfile.mkdtemp(prefix='ap-brew-test-')).resolve()
        self.addCleanup(self.cleanup, folder)  # first: a failed step still cleans up
        tap = folder / 'tap'
        self.assertEqual(build_release.main(['build', '--out', str(tap), '--base-url', tap.as_uri()]), 0)
        version = build_release.read_version()
        git(tap, 'init', '-q')
        git(tap, 'add', 'Casks/autopilot.rb')
        git(tap, 'commit', '-q', '-m', 'the cask of the test')
        brew('tap', TAP, str(tap))
        brew('install', '--cask', CASK)

        prefix = Path(brew('--prefix').stdout.strip())
        link = prefix / 'bin' / 'autopilot'
        self.assertTrue(link.is_symlink(), f'{link} is no link')
        self.assertIn('Caskroom', link.resolve().parts)

        work = folder / 'work'
        work.mkdir()
        env = build_release.smoke_env(work)
        env['PATH'] = os.pathsep.join([str(prefix / 'bin'), *SYSTEM_PATH])
        shown = subprocess.run([str(link), '--version'], cwd=str(work), env=env,
                               capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
        self.assertEqual((shown.returncode, shown.stdout.strip()),
                         (0, f'autopilot {version}'), shown.stderr)
        doctor = subprocess.run([str(link), 'doctor', '--json'], cwd=str(work), env=env,
                                capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
        self.assertEqual(doctor.returncode, 0, doctor.stderr)
        python = tuple(int(part) for part in json.loads(doctor.stdout)['python'].split('.')[:2])
        self.assertGreaterEqual(python, (3, 9))

        # Question 11: macOS ships its own /usr/bin/python3, so the check above alone would pass
        # without the dependency. The cask must install python@3 and link its python3.
        brew('list', '--formula', 'python@3')
        self.assertTrue((prefix / 'bin' / 'python3').exists(), 'no python3 in the Homebrew bin')


if __name__ == '__main__':
    unittest.main()

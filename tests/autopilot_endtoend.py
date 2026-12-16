"""The repository of an autopilot test with the fake runner, a helper that no test file runs.

`EndToEnd` is the base class of the tests that run the driver with real processes: temporary Git
repositories, a bare remote, the fake runner of test_autopilot, a fake gh and fake model CLIs.
It has no test of its own.
"""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

from test_autopilot import FAKE, python_tool  # noqa: E402
from test_autopilot_flows import DRIVER, git  # noqa: E402
from test_autopilot_steps import EpicRepo  # noqa: E402

# the model CLIs the driver checks before a run: logged in, never the real ones
FAKE_MODEL_CLI = '''\
import json, sys
if '--version' in sys.argv:
    print('cli 0.169.0')
elif 'auth' in sys.argv:
    print(json.dumps({'loggedIn': True}))
else:
    print('No findings.')
'''


class EndToEnd(EpicRepo):
    """The repository of EpicRepo (bare remote, fake gh) with the fake runner on the PATH.

    The fake runner commits its work (FAKE_MODE=commit), as the real runner does after each
    task, so publish has commits to push and design merge has a commit to merge.
    """

    def setUp(self):
        super().setUp()
        base = Path(self.tmp.name)
        fake = base / ('fake-cli.py' if os.name == 'nt' else 'fake-cli')
        fake.write_text(f'#!{sys.executable}\n' + FAKE, encoding='utf-8')
        fake.chmod(0o755)
        clis = base / 'model-clis'
        clis.mkdir()
        for name in ('claude', 'codex'):
            python_tool(clis / name, FAKE_MODEL_CLI)
        for var in ('TMUX', 'KITTY_LISTEN_ON', 'AUTOPILOT_WATCH_GAP_S', 'FAKE_FATAL'):
            self.env.pop(var, None)
        self.env.update(
            AUTOPILOT_CLI=str(fake), AUTOPILOT_BACKOFF='0', AUTOPILOT_NO_ROUTER='1',
            AUTOPILOT_LAUNCH_METHOD='popen',  # no test calls a real launchctl
            AUTOPILOT_SLEEP_GUARD='off',  # no test holds a real power assertion
            AUTOPILOT_LIMIT_MIN='1', AUTOPILOT_CODEX_LOGIN_OK='1', AUTOPILOT_TIMEOUTS='',
            AUTOPILOT_DRIVER_DIR=str(DRIVER.parent), FAKE_COUNTER=str(base / 'counter'),
            FAKE_MODE='commit', PATH=f"{clis}{os.pathsep}{self.env['PATH']}")
        # the default branch comes from the remote, whatever init.defaultBranch says
        git(self.repo, 'remote', 'set-head', 'origin', self.branch)

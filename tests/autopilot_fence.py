"""The fences of the tests: import this module in every autopilot test module.

The mirror fence: the driver mirrors its state into <git common dir>/autopilot-mirror/.
AUTOPILOT_MIRROR_FENCE (test only) limits that to the Git folders below the fence folder. The
fence here is a new empty temporary folder, so the mirror is off for every test and every child
process, and no test can write the mirror of a real repository. The mirror and kill tests set
the fence to the temporary folder that holds their own temporary repository.

The watchdog fence: AUTOPILOT_WATCHDOG=off (test only) stops the driver from starting a watchdog
and from making, changing or removing its user job, in every test and every child process.

The network fence: AUTOPILOT_NET_CHECK=on (test only) makes the network check of the driver pass with
no connection, in every test and every child process. A test of a lost network patches the check or
sets `off`.

The design fence: AUTOPILOT_DESIGN=1 (test only) says that the runner has the design step, so the old
fake runners do not refuse an epic. A test of the version check removes it with `mock.patch.dict`.

The end-stage fence: AUTOPILOT_END_STAGES=off (test only) switches the end stages of the conductor
off (publish, CI, merge), so a story stays in the stage `ran`. It works for a state root in a temp
folder only. A test of the end stages removes it with `mock.patch.dict`.

The report fence: AUTOPILOT_REPORT_MODEL=off (test only) starts no report model, so a flow ends with
no explanation. It works for a state root in a temp folder only. Only a test with a fake `claude` on
its `PATH` and its own temporary state folder removes it, with `mock.patch.dict`.

The wake fence: AUTOPILOT_WAKE=off (test only) stops the driver from typing a line into a tab, calling
`orca agent send` or showing a desktop notice, in every test and every child process. A test of a
line mocks `wake.deliver` and sets the mode itself.

The sync fence: AUTOPILOT_FSYNC=off (test only) makes the driver skip each disk sync, in every test
and every child process. On macOS one sync takes about 6 ms, and a test makes many. A test of the
sync itself removes it with `mock.patch.dict`.

The home: `temp_home` gives the test process and its children a temporary home folder. It also sets
`AGROUTER_CONFIG_DIR`, `RALPHEX_CONFIG_DIR`, `AUTOPILOT_CONFIG` and `CODEX_HOME` to paths below that
home (with `HOME` and `USERPROFILE`, six variables). The fence imports it, so each fenced test module
has them, also when it runs alone.

The agent fence: an agent of a runner can run the tests, with the mark `AUTOPILOT_AGENT` and the outbox
of its run in `AUTOPILOT_BUS_DIR`. Both go away, so no test posts to the real team chat, and the tests
give the same result for an agent and for a person.

The Orca fence: each `ORCA_*` variable and the `orca` command of the `PATH` go away. So no test
records the Orca chat or tab of the person who runs the tests, and none sends a line to it. And the
tests show that autopilot needs no Orca. A test of the Orca targets sets its own values and a fake
`orca`.
"""
import atexit
import os
from pathlib import Path
import shutil
import tempfile
from unittest import mock

import temp_home  # noqa: F401  (a test file that runs alone gets the temporary home too)

FENCE = tempfile.mkdtemp(prefix='ap-fence-')
os.environ['AUTOPILOT_MIRROR_FENCE'] = FENCE
os.environ['AUTOPILOT_WATCHDOG'] = 'off'
os.environ['AUTOPILOT_NET_CHECK'] = 'on'
os.environ['AUTOPILOT_DESIGN'] = '1'
os.environ['AUTOPILOT_END_STAGES'] = 'off'
os.environ['AUTOPILOT_REPORT_MODEL'] = 'off'
os.environ['AUTOPILOT_WAKE'] = 'off'
os.environ['AUTOPILOT_FSYNC'] = 'off'
atexit.register(shutil.rmtree, FENCE, True)


def programs_without(folder, name):
    """A new folder that offers each entry of `folder` but the program `name`; None when there is
    no other entry. The process that makes it removes it."""
    entries = [path for path in Path(folder).iterdir() if path.stem.lower() != name]
    if not entries:
        return None
    made = tempfile.mkdtemp(prefix='ap-path-')
    atexit.register(temp_home.remove, made, os.getpid())
    for path in entries:
        target = Path(made) / path.name
        try:
            target.symlink_to(path.absolute(), target_is_directory=path.is_dir())
        except OSError:  # Windows without the right to make links
            if path.is_file():
                shutil.copy2(path, target)
    return made


def path_without(name, path):
    """`path` (a PATH value) with no program `name`. The other programs of its folder stay."""
    folders = []
    for folder in path.split(os.pathsep):
        if folder and shutil.which(name, path=folder):
            folder = programs_without(folder, name)
            if folder is None:
                continue
        folders.append(folder)
    return os.pathsep.join(folders)


for variable in [name for name in os.environ if name.startswith('ORCA_')]:
    del os.environ[variable]
# a fix model or an agent of a runner can run the tests
for variable in ('AUTOPILOT_DECISION', 'AUTOPILOT_AGENT', 'AUTOPILOT_BUS_DIR'):
    os.environ.pop(variable, None)
os.environ['PATH'] = path_without('orca', os.environ.get('PATH', ''))


def limits(case, **values):
    """Give the test `case`, and the processes that it starts, its own user autopilot config with
    these `[limits]` keys. A second call replaces the keys."""
    folder = tempfile.mkdtemp(prefix='ap-limits-')
    case.addCleanup(shutil.rmtree, folder, True)
    path = Path(folder) / 'config'
    path.write_text('[limits]\n' + ''.join(f'{key} = {value}\n' for key, value in values.items()),
                    encoding='utf-8')
    patcher = mock.patch.dict(os.environ, {'AUTOPILOT_CONFIG': str(path)})
    patcher.start()
    case.addCleanup(patcher.stop)

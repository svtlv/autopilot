"""The install scripts of the autopilot CLI: `scripts/install.sh` and `scripts/install-windows.ps1`.

Each test installs a dry-run archive of `build_release.build` (or an archive of `craft_release`)
from a local folder (`AUTOPILOT_RELEASE_DIR`). No test reaches the network, the real home folder or
the real state folder: each test uses its own `mkdtemp` folder, and each subprocess gets
`build_release.smoke_env(work)` plus the variables of the script, all below that folder.

This file does not import `autopilot_fence`: the scripts run the driver with `--version` only, and
`smoke_env` holds the isolation of that run.
"""
import hashlib
import io
import os
from pathlib import Path
import shutil
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import build_release  # noqa: E402

INSTALL_SH = ROOT / 'scripts' / 'install.sh'
INSTALL_PS1 = ROOT / 'scripts' / 'install-windows.ps1'
RUN_TIMEOUT_S = 180
POSIX = sys.platform != 'win32'
WINDOWS = sys.platform == 'win32'
# Windows PowerShell on Windows, PowerShell 7 elsewhere (the CI runners of Linux and macOS have it)
POWERSHELL = (shutil.which('powershell') if WINDOWS else None) or shutil.which('pwsh')
OS_NAME = 'darwin' if sys.platform == 'darwin' else 'linux'
# the tags that the scripts and `TAG_PATTERN` must judge in the same way: (tag, valid)
TAG_TABLE = (('v2.0.0', True), ('v0.9.0', True), ('v1.0.0-rc.1', True), ('v10.20.30', True),
             ('1.0.0', False), ('v1.0', False), ('v1.0.0-RC1', False), ('v01.0.0', False),
             ('v1.0.0\nv1.0.0', False), ('v1.0.0 ', False), ('v1.0.0-', False), ('vx.0.0', False))


def craft_release(dest, version, members, modes=None):
    """Write `autopilot_<version>_<os>.tar.gz` and a matching `checksums.txt` into the new folder `dest`.

    `members` is a list of `(name, kind, value)`: kind `file` (value: bytes), `dir`, `symlink` or
    `hardlink` (value: the link target). The name may be absolute or hold `..`. The mode is 0755 for a
    folder and the launcher `autopilot`, and 0644 for any other file; `modes` maps a name to another
    mode. The archive and its SHA-256 are right: a test that needs a bad archive uses this helper and
    never edits the shared release folder of `build_release.build`. The path of the archive."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    modes = modes or {}
    name = f'autopilot_{version}_{OS_NAME}.tar.gz'
    path = dest / name
    with tarfile.open(path, 'w:gz', format=tarfile.GNU_FORMAT) as tar:
        for member, kind, value in members:
            info = tarfile.TarInfo(member)
            info.mtime = build_release.MTIME
            info.mode = modes.get(member, 0o755 if kind == 'dir' or member == 'autopilot' else 0o644)
            if kind == 'dir':
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            elif kind == 'symlink':
                info.type, info.linkname = tarfile.SYMTYPE, value
                tar.addfile(info)
            elif kind == 'hardlink':
                info.type, info.linkname = tarfile.LNKTYPE, value
                tar.addfile(info)
            else:
                info.size = len(value)
                tar.addfile(info, io.BytesIO(value))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (dest / 'checksums.txt').write_bytes(f'{digest}  {name}\n'.encode('utf-8'))
    return path


def good_members(version, printed=None):
    """The members of a small archive whose launcher prints `autopilot <printed or version>`."""
    launcher = f'#!/bin/sh\necho "autopilot {printed or version}"\n'.encode('utf-8')
    return [('autopilot', 'file', launcher), ('LICENSE', 'file', b'license\n'),
            ('README.md', 'file', b'readme\n'), ('lib', 'dir', None),
            ('lib/autopilot.py', 'file', b'print("fixture")\n')]


def craft_zip(dest, version, members):
    """Write `autopilot_<version>_windows.zip` and a matching `checksums.txt` into the folder `dest`.

    `members` is a list of `(name, bytes)`; the name may be absolute or hold `..`. The path."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    name = f'autopilot_{version}_windows.zip'
    path = dest / name
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for member, data in members:
            info = zipfile.ZipInfo(member, date_time=build_release.STAMP)
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (dest / 'checksums.txt').write_bytes(f'{digest}  {name}\n'.encode('utf-8'))
    return path


def good_zip_members(version, printed=None):
    """The members of a small Windows archive whose launcher prints `autopilot <printed or version>`."""
    launcher = f'@echo off\r\necho autopilot {printed or version}\r\n'.encode('utf-8')
    return [('autopilot.cmd', launcher), ('LICENSE', b'license\n'), ('README.md', b'readme\n'),
            ('lib/autopilot.py', f'print("fixture {version}")\n'.encode('utf-8'))]


class Release:
    """One dry-run release of `build_release.build` in its own folder, made once for a test class."""

    def __init__(self):
        self.folder = Path(tempfile.mkdtemp(prefix='ap-install-release-')).resolve()
        build_release.build(self.folder)
        self.version = build_release.read_version()

    def close(self):
        shutil.rmtree(self.folder, ignore_errors=True)  # only the folder that this object made


class InstallCase(unittest.TestCase):
    """A base: a new work folder for each test, and the environment of one script run."""

    release = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.release = Release()
        cls.addClassCleanup(cls.release.close)

    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix='ap-install-')).resolve()
        self.addCleanup(shutil.rmtree, self.work, True)  # only the folder that this test made
        self.version = self.release.version
        self.tag = 'v' + self.version

    def env(self, **more):
        """The isolated environment: `smoke_env` plus the variables of the install scripts."""
        env = build_release.smoke_env(self.work)
        for name in ('AUTOPILOT_VERSION', 'AUTOPILOT_RELEASE_DIR', 'AUTOPILOT_BIN_DIR',
                     'AUTOPILOT_DATA_DIR', 'AUTOPILOT_INSTALL_DIR', 'XDG_DATA_HOME'):
            env.pop(name, None)
        env.update(more)
        return env

    def tree(self, *parts):
        return self.work.joinpath(*parts)


@unittest.skipUnless(POSIX and shutil.which('sh'), 'install.sh needs a POSIX shell')
class InstallSh(InstallCase):
    """`scripts/install.sh`."""

    def paths(self, name='bin with spaces', data='data with spaces'):
        return self.tree(name), self.tree(data)

    def posix_env(self, release=None, version=None, **more):
        bin_dir, data_dir = self.paths()
        values = {'AUTOPILOT_RELEASE_DIR': str(release or self.release.folder),
                  'AUTOPILOT_VERSION': self.tag if version is None else version,
                  'AUTOPILOT_BIN_DIR': str(bin_dir), 'AUTOPILOT_DATA_DIR': str(data_dir)}
        values.update(more)
        return self.env(**values)

    def run_install(self, env):
        return subprocess.run(['sh', str(INSTALL_SH)], cwd=str(self.work), env=env,
                              capture_output=True, text=True, timeout=RUN_TIMEOUT_S)

    def install(self, env=None):
        done = self.run_install(env or self.posix_env())
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done

    def assertNothingInstalled(self, bin_dir=None, data_dir=None):
        bin_dir, data_dir = (bin_dir or self.paths()[0]), (data_dir or self.paths()[1])
        self.assertFalse((bin_dir / 'autopilot').exists() or (bin_dir / 'autopilot').is_symlink())
        leftovers = [p.name for p in data_dir.iterdir()] if data_dir.is_dir() else []
        self.assertEqual(leftovers, [])

    def version_of(self, command, env):
        done = subprocess.run([str(command), '--version'], cwd=str(self.work), env=env,
                              capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def tools(self, **scripts):
        """A folder of fake commands, for the front of PATH. `scripts` maps a name to its text."""
        folder = self.tree('fake tools')
        folder.mkdir(exist_ok=True)
        for name, text in scripts.items():
            path = folder / name
            path.write_text('#!/bin/sh\n' + text, encoding='utf-8')
            path.chmod(0o755)
        return folder

    def test_install_from_a_release_folder_with_spaces(self):
        env = self.posix_env()
        done = self.install(env)
        bin_dir, data_dir = self.paths()
        link = bin_dir / 'autopilot'
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link), str(data_dir / self.version / 'autopilot'))
        self.assertIn(f'Installed {self.tag}', done.stdout)
        self.assertTrue((data_dir / self.version / 'lib' / 'autopilot.py').is_file())
        # the installed tree is the archive: no bytecode of the staged run, no staging folder
        self.assertEqual([p for p in (data_dir).rglob('__pycache__')], [])
        self.assertEqual([p.name for p in data_dir.iterdir()], [self.version])
        self.assertEqual(sorted(p.name for p in bin_dir.iterdir()), ['autopilot'])
        self.assertEqual(stat.S_IMODE((data_dir / self.version).stat().st_mode), 0o755)
        # last: this run may write bytecode into the installed tree
        self.assertEqual(self.version_of(link, env), f'autopilot {self.version}')

    def test_default_paths_reinstall_and_a_second_version(self):
        env = self.posix_env()
        for name in ('AUTOPILOT_BIN_DIR', 'AUTOPILOT_DATA_DIR'):
            env.pop(name)
        home = Path(env['HOME'])
        link, data = home / '.local' / 'bin' / 'autopilot', home / '.local' / 'share' / 'autopilot'
        self.install(env)
        self.assertEqual(os.readlink(link), str(data / self.version / 'autopilot'))
        self.assertEqual(self.version_of(link, env), f'autopilot {self.version}')
        again = self.install(env)  # the same version again
        self.assertIn('do not reinstall the same version while a flow runs', again.stdout)
        self.assertEqual([p.name for p in data.iterdir()], [self.version])
        other = craft_release(self.tree('other release'), '9.9.9', good_members('9.9.9'))
        env['AUTOPILOT_RELEASE_DIR'], env['AUTOPILOT_VERSION'] = str(other.parent), 'v9.9.9'
        self.install(env)
        self.assertEqual(sorted(p.name for p in data.iterdir()), sorted([self.version, '9.9.9']))
        self.assertEqual(os.readlink(link), str(data / '9.9.9' / 'autopilot'))
        self.assertEqual(self.version_of(link, env), 'autopilot 9.9.9')
        # XDG_DATA_HOME moves the default data folder
        env['XDG_DATA_HOME'] = str(self.tree('xdg'))
        self.install(env)
        self.assertTrue((self.tree('xdg') / 'autopilot' / '9.9.9' / 'autopilot').is_file())

    def test_a_bad_checksum_keeps_the_old_install(self):
        env = self.posix_env()
        self.install(env)
        bin_dir, data_dir = self.paths()
        before = os.readlink(bin_dir / 'autopilot')
        marker = data_dir / self.version / 'marker'
        marker.write_text('old', encoding='utf-8')
        bad = self.tree('bad release')
        bad.mkdir()
        archive = build_release.archive_name(self.version, OS_NAME)
        shutil.copy(self.release.folder / archive, bad / archive)
        (bad / 'checksums.txt').write_text(f'{"0" * 64}  {archive}\n', encoding='utf-8')
        done = self.run_install(self.posix_env(release=bad))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('checksum mismatch', done.stderr)
        for text in ('', f'{"a" * 64}  other.tar.gz\n', f'{"z" * 64}  {archive}\n'):
            (bad / 'checksums.txt').write_text(text, encoding='utf-8')
            done = self.run_install(self.posix_env(release=bad))
            self.assertNotEqual(done.returncode, 0)
            self.assertIn('missing or invalid checksum', done.stderr)
        self.assertEqual(os.readlink(bin_dir / 'autopilot'), before)
        self.assertEqual(marker.read_text(encoding='utf-8'), 'old')

    @unittest.skipIf(not hasattr(os, 'geteuid') or os.geteuid() == 0, 'root can write anywhere')
    def test_a_failed_swap_keeps_the_old_version_folder(self):
        env = self.posix_env()
        self.install(env)
        bin_dir, data_dir = self.paths()
        marker = data_dir / self.version / 'marker'
        marker.write_text('old', encoding='utf-8')
        # a fake `mv` that fails only for the move of the staging folder: the old folder is then
        # already aside, and the script must put it back
        fake = self.tree('fake bin')
        fake.mkdir()
        (fake / 'mv').write_text('#!/bin/sh\ncase "$1" in */.stage.*) exit 1 ;; esac\nexec /bin/mv "$@"\n',
                                 encoding='utf-8')
        (fake / 'mv').chmod(0o755)
        failing = dict(env, PATH=str(fake) + os.pathsep + env['PATH'])
        done = self.run_install(failing)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('cannot move the new install', done.stderr)
        self.assertEqual(marker.read_text(encoding='utf-8'), 'old')
        self.assertEqual([p.name for p in data_dir.iterdir()], [self.version])
        self.assertEqual(os.readlink(bin_dir / 'autopilot'), str(data_dir / self.version / 'autopilot'))
        self.assertEqual(self.version_of(bin_dir / 'autopilot', env), f'autopilot {self.version}')

    def test_a_file_or_a_folder_at_the_command_path_is_refused(self):
        bin_dir, data_dir = self.paths()
        bin_dir.mkdir()
        target = bin_dir / 'autopilot'
        for make, kind in ((lambda: target.write_text('copied launcher', encoding='utf-8'), 'a file'),
                           (lambda: target.mkdir(), 'a folder'),
                           (lambda: target.symlink_to(self.tree('some folder'), True), 'a link to a folder')):
            with self.subTest(kind):
                if target.is_symlink() or target.is_file():
                    target.unlink()
                elif target.is_dir():
                    target.rmdir()
                (self.tree('some folder')).mkdir(exist_ok=True)
                make()
                before = (target.is_symlink(), target.is_file(), target.is_dir())
                done = self.run_install(self.posix_env())
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(str(target), done.stderr)
                self.assertEqual((target.is_symlink(), target.is_file(), target.is_dir()), before)
                self.assertFalse(data_dir.exists())
        # a link to a file or a broken link is ours to replace
        target.rmdir() if target.is_dir() and not target.is_symlink() else target.unlink()
        target.symlink_to(self.tree('gone'))
        self.install()
        self.assertEqual(os.readlink(target), str(data_dir / self.version / 'autopilot'))

    def test_a_bad_archive_installs_nothing(self):
        outside = self.tree('outside')
        outside.mkdir()
        version = '9.9.9'
        base = good_members(version)
        cases = {
            'symbolic link': base + [('lib/link', 'symlink', str(outside))],
            'symbolic link to a file': base + [('lib/link', 'symlink', 'autopilot.py')],
            'hard link': base + [('lib/hard', 'hardlink', 'lib/autopilot.py')],
            'absolute path': base + [(str(outside / 'marker'), 'file', b'x')],
            'dotdot path': base + [('../marker', 'file', b'x')],
            'inner dotdot path': base + [('lib/../../marker', 'file', b'x')],
            'no launcher': [m for m in base if m[0] != 'autopilot'],
            'no entry file': [m for m in base if m[0] != 'lib/autopilot.py'],
            'launcher is a link': [m for m in base if m[0] != 'autopilot'] + [('autopilot', 'symlink', 'LICENSE')],
        }
        for label, members in cases.items():
            with self.subTest(label):
                release = craft_release(self.tree('bad ' + label.replace(' ', '-')), version, members)
                done = self.run_install(self.posix_env(release=release.parent, version='v' + version))
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertRegex(done.stderr, 'unsafe archive member|the archive has no')
                self.assertNothingInstalled()
                self.assertFalse((self.work / 'marker').exists())
                self.assertFalse((outside / 'marker').exists())
                self.assertFalse((self.paths()[1].parent / 'marker').exists())
                self.assertEqual(sorted(p.name for p in outside.iterdir()), [])

    def test_a_launcher_that_prints_another_version_is_refused(self):
        release = craft_release(self.tree('mismatch'), '9.9.9', good_members('9.9.9', printed='9.9.8'))
        done = self.run_install(self.posix_env(release=release.parent, version='v9.9.9'))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('autopilot 9.9.8', done.stderr)
        self.assertNothingInstalled()

    def test_the_tag_check_agrees_with_tag_pattern(self):
        for tag, valid in TAG_TABLE:
            with self.subTest(tag=tag):
                self.assertEqual(bool(build_release.TAG_PATTERN.fullmatch(tag)), valid)
                done = self.run_install(self.posix_env(version=tag, release=self.tree('none')))
                self.assertEqual('invalid release tag' not in done.stderr, valid, done.stderr)
                self.assertNotEqual(done.returncode, 0)  # the folder holds no archive of these tags

    def test_the_latest_lookup_and_an_empty_answer(self):
        fixtures = self.tree('fixtures')
        shutil.copytree(self.release.folder, fixtures)
        (fixtures / 'latest').write_text(f'{{"tag_name": "{self.tag}"}}\n', encoding='utf-8')
        curl = ('out=; url=\nwhile [ $# -gt 0 ]; do case $1 in -o) out=$2; shift ;; https://*) url=$1 ;; esac; shift; done\n'
                'src=$TEST_FIXTURES/${url##*/}\n[ -f "$src" ] || exit 22\n'
                'if [ -n "$out" ]; then cp "$src" "$out"; else cat "$src"; fi\n')
        tools = self.tools(curl=curl)
        env = self.posix_env(PATH=f'{tools}{os.pathsep}{os.environ["PATH"]}', TEST_FIXTURES=str(fixtures))
        for name in ('AUTOPILOT_RELEASE_DIR', 'AUTOPILOT_VERSION'):
            env.pop(name)
        self.install(env)
        self.assertEqual(self.version_of(self.paths()[0] / 'autopilot', env), f'autopilot {self.version}')
        (fixtures / 'latest').write_text('{"message": "Not Found"}\n', encoding='utf-8')
        done = self.run_install(env)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('invalid release tag', done.stderr)
        # a release folder with no pinned version has no latest to ask
        done = self.run_install(self.posix_env(version=''))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('AUTOPILOT_RELEASE_DIR needs AUTOPILOT_VERSION', done.stderr)

    def test_an_unsupported_os_is_refused(self):
        tools = self.tools(uname='echo FreeBSD\n')
        done = self.run_install(self.posix_env(PATH=f'{tools}{os.pathsep}{os.environ["PATH"]}'))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('unsupported OS: FreeBSD', done.stderr)
        self.assertNothingInstalled()

    def test_a_missing_python_prints_the_install_steps(self):
        tools = self.tools(python3='exit 1\n', python='exit 1\n', py='exit 1\n')
        done = self.run_install(self.posix_env(PATH=f'{tools}{os.pathsep}{os.environ["PATH"]}'))
        self.assertEqual(done.returncode, 1)
        self.assertIn('autopilot needs Python 3.9 or newer', done.stderr)
        for step in ('brew install python', 'sudo apt install python3', 'sudo dnf install python3'):
            self.assertIn(step, done.stderr)
        self.assertNothingInstalled()

    def test_the_path_hints(self):
        bin_dir = self.paths()[0]
        outside = f'{self.tree("elsewhere")}{os.pathsep}{os.environ["PATH"]}'
        done = self.install(self.posix_env(PATH=outside))
        self.assertIn(f'Add {bin_dir} to your shell PATH', done.stdout)
        on_path = self.posix_env(PATH=f'{bin_dir}{os.pathsep}{os.environ["PATH"]}')
        done = self.install(on_path)
        self.assertNotIn('to your shell PATH', done.stdout)
        self.assertIn('Verify with: autopilot --version', done.stdout)
        self.assertNotIn('another autopilot', done.stdout)
        # another autopilot first on PATH (for example a Homebrew one) gets a note
        other = self.tools(autopilot='echo other\n')
        done = self.install(self.posix_env(PATH=f'{other}{os.pathsep}{bin_dir}{os.pathsep}{os.environ["PATH"]}'))
        self.assertIn(f'another autopilot comes first on PATH: {other / "autopilot"}', done.stdout)

    def test_the_script_file(self):
        data = INSTALL_SH.read_bytes()
        self.assertTrue(data.startswith(b'#!/bin/sh\n'))
        self.assertNotIn(b'\r', data)
        self.assertNotIn(b'__pycache__/', data)
        try:
            done = subprocess.run(['git', 'ls-files', '-s', 'scripts/install.sh'], cwd=ROOT,
                                  capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            self.skipTest('no git')
        if done.returncode or not done.stdout:
            self.skipTest('scripts/install.sh is not in a Git index')
        self.assertEqual(done.stdout.split()[0], '100755')
        self.assertTrue(os.access(INSTALL_SH, os.X_OK))


@unittest.skipUnless(POWERSHELL, 'install-windows.ps1 needs powershell (Windows) or pwsh')
class InstallPs1(InstallCase):
    """`scripts/install-windows.ps1`. CI on the three systems is the real check of this class."""

    def install_dir(self):
        return self.tree('install with spaces')

    def ps_env(self, release=None, version=None, **more):
        for name in ('tmp', 'local app data'):
            self.tree(name).mkdir(exist_ok=True)
        values = {'AUTOPILOT_RELEASE_DIR': str(release or self.release.folder),
                  'AUTOPILOT_VERSION': self.tag if version is None else version,
                  'AUTOPILOT_INSTALL_DIR': str(self.install_dir()), 'AUTOPILOT_NO_PATH_UPDATE': '1',
                  'LOCALAPPDATA': str(self.tree('local app data')),
                  'TMPDIR': str(self.tree('tmp')), 'TEMP': str(self.tree('tmp')), 'TMP': str(self.tree('tmp'))}
        values.update(more)
        return self.env(**values)

    def run_install(self, env):
        return subprocess.run([POWERSHELL, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(INSTALL_PS1)],
                              cwd=str(self.work), env=env, capture_output=True, text=True, timeout=RUN_TIMEOUT_S)

    def install(self, env=None):
        done = self.run_install(env or self.ps_env())
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done

    def output(self, done):
        return done.stdout + done.stderr

    def says(self, text, done):
        """True when the output holds text. PowerShell colors an error, wraps it at the console width
        (Windows PowerShell inside a word) and starts each line with ` | `: so the comparison
        ignores colors, spaces and `|`."""
        def plain(value):
            return re.sub(r'\x1b\[[0-9;]*m|[\s|]', '', value)
        return plain(text) in plain(self.output(done))

    def assertSays(self, text, done):
        self.assertTrue(self.says(text, done), f'{text!r} is not in:\n{self.output(done)}')

    def assertNothingInstalled(self, folder=None):
        self.assertFalse((folder or self.install_dir()).exists())
        self.assertNothingInstalledTemp()

    def assertInstalled(self, folder, version, env):
        self.assertTrue((folder / 'autopilot.cmd').is_file())
        self.assertTrue((folder / 'lib' / 'autopilot.py').is_file())
        self.assertEqual([p for p in folder.rglob('__pycache__')], [])
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         sorted(['autopilot.cmd', 'lib', 'LICENSE', 'README.md']))
        if WINDOWS:  # a .cmd file cannot run elsewhere
            done = subprocess.run([str(folder / 'autopilot.cmd'), '--version'], cwd=str(self.work), env=env,
                                  capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
            self.assertEqual(done.stdout.strip(), f'autopilot {version}', done.stderr)

    def fake_python(self):
        """A folder with a python3, python and py that fail, for the front of PATH."""
        folder = self.tree('fake python')
        folder.mkdir(exist_ok=True)
        for name in ('python3', 'python', 'py'):
            if WINDOWS:
                (folder / f'{name}.cmd').write_text('@exit /b 1\r\n', encoding='utf-8')
            else:
                path = folder / name
                path.write_text('#!/bin/sh\nexit 1\n', encoding='utf-8')
                path.chmod(0o755)
        return folder

    def test_install_to_a_folder_with_spaces_the_default_path_and_a_reinstall(self):
        env = self.ps_env()
        done = self.install(env)
        self.assertIn(f'Installed {self.tag}', done.stdout)
        self.assertInstalled(self.install_dir(), self.version, env)
        self.assertNothingInstalledTemp()
        # a reinstall of the same version, then an upgrade, replace the lib folder
        (self.install_dir() / 'lib' / 'stale.txt').write_text('old', encoding='utf-8')
        self.install(env)
        self.assertFalse((self.install_dir() / 'lib' / 'stale.txt').exists())
        other = craft_zip(self.tree('other release'), '9.9.9', good_zip_members('9.9.9'))
        env = self.ps_env(release=other.parent, version='v9.9.9')
        self.install(env)
        self.assertInstalled(self.install_dir(), '9.9.9', env)
        self.assertIn('fixture 9.9.9', (self.install_dir() / 'lib' / 'autopilot.py').read_text(encoding='utf-8'))
        self.assertFalse((self.install_dir() / 'lib.old').exists())
        # the default folder is below LOCALAPPDATA
        env = self.ps_env()
        env.pop('AUTOPILOT_INSTALL_DIR')
        self.install(env)
        self.assertInstalled(self.tree('local app data', 'Programs', 'autopilot'), self.version, env)

    def assertNothingInstalledTemp(self):
        """The script removes its own temp folder (the runtime may keep a folder of its own there)."""
        self.assertEqual([p.name for p in self.tree('tmp').iterdir() if p.name.startswith('autopilot-')], [])

    def test_a_failed_copy_restores_the_old_install(self):
        env = self.ps_env()
        self.install(env)
        folder = self.install_dir()
        (folder / 'lib' / 'marker').write_text('old', encoding='utf-8')
        launcher = (folder / 'autopilot.cmd').read_bytes()
        done = self.run_install(self.ps_env(AUTOPILOT_INSTALL_TEST_FAIL='1'))
        self.assertNotEqual(done.returncode, 0)
        self.assertSays('The old install is back', done)
        self.assertEqual((folder / 'lib' / 'marker').read_text(encoding='utf-8'), 'old')
        self.assertEqual((folder / 'autopilot.cmd').read_bytes(), launcher)
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         sorted(['autopilot.cmd', 'lib', 'LICENSE', 'README.md']))
        self.assertNothingInstalledTemp()
        # a first install that fails leaves no lib folder
        fresh = self.tree('fresh')
        done = self.run_install(self.ps_env(AUTOPILOT_INSTALL_DIR=str(fresh), AUTOPILOT_INSTALL_TEST_FAIL='1'))
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(sorted(p.name for p in fresh.iterdir()), [])

    def test_a_bad_checksum_keeps_the_old_install(self):
        env = self.ps_env()
        self.install(env)
        folder = self.install_dir()
        (folder / 'lib' / 'marker').write_text('old', encoding='utf-8')
        bad = self.tree('bad release')
        bad.mkdir()
        archive = build_release.archive_name(self.version, 'windows')
        shutil.copy(self.release.folder / archive, bad / archive)
        (bad / 'checksums.txt').write_text(f'{"0" * 64}  {archive}\n', encoding='utf-8')
        done = self.run_install(self.ps_env(release=bad))
        self.assertNotEqual(done.returncode, 0)
        self.assertSays('checksum mismatch', done)
        for text in ('', f'{"a" * 64}  other.zip\n', f'{"z" * 64}  {archive}\n'):
            (bad / 'checksums.txt').write_text(text, encoding='utf-8')
            done = self.run_install(self.ps_env(release=bad))
            self.assertNotEqual(done.returncode, 0)
            self.assertSays('missing or invalid checksum', done)
        self.assertEqual((folder / 'lib' / 'marker').read_text(encoding='utf-8'), 'old')
        self.assertNothingInstalledTemp()

    def test_a_bad_archive_installs_nothing(self):
        outside = self.tree('outside')
        outside.mkdir()
        base = good_zip_members('9.9.9')
        cases = {
            'absolute path': base + [(str(outside / 'marker').replace('\\', '/'), b'x')],
            'leading slash': base + [('/marker', b'x')],
            'drive path': base + [('C:/marker', b'x')],
            'dotdot path': base + [('../marker', b'x')],
            'inner dotdot path': base + [('lib/../../marker', b'x')],
            'backslash dotdot path': base + [('lib\\..\\..\\marker', b'x')],
            'no launcher': [m for m in base if m[0] != 'autopilot.cmd'],
            'no entry file': [m for m in base if m[0] != 'lib/autopilot.py'],
        }
        for label, members in cases.items():
            with self.subTest(label):
                release = craft_zip(self.tree('bad ' + label.replace(' ', '-')), '9.9.9', members)
                done = self.run_install(self.ps_env(release=release.parent, version='v9.9.9'))
                self.assertNotEqual(done.returncode, 0, self.output(done))
                self.assertTrue(self.says('unsafe archive member', done)
                                or self.says('the archive has no', done), self.output(done))
                self.assertNothingInstalled()
                self.assertFalse((self.work / 'marker').exists())
                self.assertFalse((outside / 'marker').exists())
                self.assertEqual(sorted(p.name for p in outside.iterdir()), [])

    @unittest.skipUnless(WINDOWS, 'a .cmd launcher runs only on Windows')
    def test_a_launcher_that_prints_another_version_is_refused(self):
        release = craft_zip(self.tree('mismatch'), '9.9.9', good_zip_members('9.9.9', printed='9.9.8'))
        done = self.run_install(self.ps_env(release=release.parent, version='v9.9.9'))
        self.assertNotEqual(done.returncode, 0)
        self.assertSays('autopilot 9.9.8', done)
        self.assertNothingInstalled()

    def test_the_tag_check_agrees_with_tag_pattern(self):
        for tag, valid in TAG_TABLE:
            with self.subTest(tag=tag):
                self.assertEqual(bool(build_release.TAG_PATTERN.fullmatch(tag)), valid)
                done = self.run_install(self.ps_env(version=tag, release=self.tree('none')))
                self.assertEqual(not self.says('invalid release tag', done), valid, self.output(done))
                self.assertNotEqual(done.returncode, 0)  # the folder holds no archive of these tags
        done = self.run_install(self.ps_env(version=''))  # a release folder with no pinned version
        self.assertNotEqual(done.returncode, 0)
        self.assertSays('AUTOPILOT_RELEASE_DIR needs AUTOPILOT_VERSION', done)

    def test_a_missing_python_prints_the_install_steps(self):
        fake = self.fake_python()
        done = self.run_install(self.ps_env(PATH=f'{fake}{os.pathsep}{os.environ["PATH"]}'))
        self.assertNotEqual(done.returncode, 0)
        text = self.output(done)
        self.assertIn('autopilot needs Python 3.9 or newer', text)
        self.assertIn('winget install Python.Python.3.13', text)
        self.assertNothingInstalled()


class Ps1Text(unittest.TestCase):
    """The text of `install-windows.ps1`: no PowerShell is needed. It must work through `irm | iex`,
    which the `-File` tests of `InstallPs1` do not cover."""

    @classmethod
    def setUpClass(cls):
        cls.data = INSTALL_PS1.read_bytes()
        cls.text = cls.data.decode('ascii')

    def test_it_uses_no_command_of_a_script_module(self):
        """Windows PowerShell that PowerShell 7 starts does not find these two commands."""
        code = '\n'.join(self.code_lines())
        for name in ('Get-FileHash', 'Expand-Archive'):
            self.assertNotIn(name, code)

    def code_lines(self):
        return [line for line in self.text.split('\n') if line.strip() and not line.lstrip().startswith('#')]

    def test_it_is_one_block_that_iex_accepts(self):
        lines = self.code_lines()
        self.assertEqual(lines[0], '& {')
        self.assertEqual(lines[-1], '}')
        for pattern in (r'(?m)^\s*param\b', r'(?m)^\s*exit\b', r'Read-Host', r'Write-Error', r'(?m)^\s*return\b.*\bexit'):
            self.assertIsNone(re.search(pattern, self.text), pattern)
        self.assertIn('throw ', self.text)
        self.assertIn('$ErrorActionPreference = "Stop"', self.text)

    def test_it_is_ascii_with_lf_and_the_attribute_rule(self):
        self.assertNotIn(b'\r', self.data)
        self.assertTrue(all(byte < 128 for byte in self.data))
        rules = (ROOT / '.gitattributes').read_text(encoding='utf-8').split('\n')
        self.assertIn('*.ps1 text eol=lf', rules)

    def test_the_switch_guards_the_user_path_write(self):
        guard = '        if ($env:AUTOPILOT_NO_PATH_UPDATE -ne "1") {\n'
        self.assertEqual(self.text.count(guard), 1)
        start = self.text.index(guard)
        end = self.text.index('\n        }\n', start)
        block = self.text[start:end]
        self.assertEqual(block.count('[Environment]::SetEnvironmentVariable('), 1)
        self.assertEqual(self.text.count('[Environment]::SetEnvironmentVariable('), 1)

    def test_the_tag_pattern_ends_with_a_string_end(self):
        # `$` also matches before a final line end, so the pattern uses \z
        self.assertIn(r"-cnotmatch '^v(0|[1-9][0-9]*)", self.text)
        line = next(line for line in self.text.split('\n') if '-cnotmatch' in line)
        self.assertIn(r'?\z', line)


class CraftRelease(unittest.TestCase):
    """The helper writes an archive with the members that a test asks for, and a right checksum."""

    def test_it_writes_odd_members_and_a_matching_checksum(self):
        work = Path(tempfile.mkdtemp(prefix='ap-craft-')).resolve()
        self.addCleanup(shutil.rmtree, work, True)
        members = good_members('1.2.3') + [('/abs/file', 'file', b'x'), ('../up', 'file', b'y'),
                                           ('l', 'symlink', 'LICENSE'), ('h', 'hardlink', 'LICENSE')]
        path = craft_release(work / 'rel', '1.2.3', members, modes={'LICENSE': 0o600})
        with tarfile.open(path) as tar:
            names = {m.name: m for m in tar}
        self.assertEqual(set(names), {m[0] for m in members})
        self.assertEqual(names['autopilot'].mode, 0o755)
        self.assertEqual(names['LICENSE'].mode, 0o600)
        self.assertEqual(names['lib'].mode, 0o755)
        self.assertTrue(names['l'].issym() and names['h'].islnk())
        line = (work / 'rel' / 'checksums.txt').read_text(encoding='utf-8')
        self.assertEqual(line, f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n')


if __name__ == '__main__':
    unittest.main()

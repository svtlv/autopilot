#!/usr/bin/env python3
"""Build and check the release files of the autopilot CLI.

    python3 scripts/build_release.py build [--out DIR] [--base-url URL]
    python3 scripts/build_release.py check-tag TAG
    python3 scripts/build_release.py smoke DIST

build      write one archive for each OS, `checksums.txt` and `Casks/autopilot.rb` below --out
           (default `dist`). The build is repeatable: two builds give equal bytes.
check-tag  fail when TAG is not `v` + a semantic version, or when it differs from `v` + VERSION
smoke      unpack the archive of this OS from DIST in a new folder and run `autopilot --version`

The version is the line of `cli/autopilot_driver/data/VERSION`. The script writes below --out only:
it never writes the `Casks/` folder of the repository (the release pull request does). It uses the
standard library only and runs on Python 3.9.
"""
import argparse
import calendar
import gzip
import hashlib
import io
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'cli'
PACKAGE = CLI / 'autopilot_driver'
VERSION_FILE = PACKAGE / 'data' / 'VERSION'
PROJECT = 'autopilot'
HOMEPAGE = 'https://github.com/svtlv/autopilot'
# `#{version}` is Ruby text of the cask: Homebrew puts the version of the cask in it
RUBY_VERSION = '#{version}'
DEFAULT_BASE_URL = HOMEPAGE + '/releases/download/v' + RUBY_VERSION

# the one source of the tag format: `v` + a semantic version of any major version, with a lower
# case suffix (the module proxy and the file names need no case escaping)
TAG_PATTERN = re.compile(r'v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)'
                         r'(-[0-9a-z-]+(\.[0-9a-z-]+)*)?')  # matched with fullmatch: no `$` before a line end

# one archive for each OS (no CPU split: the launcher and the driver are plain text)
OS_NAMES = ('linux', 'darwin', 'windows')
LAUNCHER = {'linux': 'autopilot', 'darwin': 'autopilot', 'windows': 'autopilot.cmd'}
STAMP = (2026, 1, 1, 0, 0, 0)  # the time of each entry of each archive
MTIME = calendar.timegm(STAMP)
MODE_PLAIN = 0o644
MODE_RUN = 0o755
SKIPPED_DIRS = ('__pycache__',)
SKIPPED_NAMES = ('.DS_Store',)
SKIPPED_SUFFIXES = ('.pyc', '.pyo')
# the files that the unpacked archive must hold, besides its launcher
EXPECTED = ('LICENSE', 'README.md', 'lib/autopilot.py', 'lib/autopilot_driver/__init__.py',
            'lib/autopilot_driver/data/VERSION')
CHECKSUMS = 'checksums.txt'
CASK = 'Casks/autopilot.rb'
# the variables that a smoke run sets to its own folder (see "Autopilot Test Isolation" of AGENTS.md)
SMOKE_FIXED = {'AUTOPILOT_WATCHDOG': 'off', 'AUTOPILOT_NET_CHECK': 'on', 'AUTOPILOT_WAKE': 'off',
               'PYTHONUTF8': '1'}
SMOKE_REMOVED = ('CLAUDE_CONFIG_DIR', 'AUTOPILOT_SESSION', 'AUTOPILOT_DRIVER_DIR', 'PYTHONPATH')
SMOKE_TIMEOUT_S = 120


class ReleaseError(Exception):
    """A release check fails: the text goes to the user."""


def read_version():
    """The version of the CLI: the one line of `data/VERSION`, checked against the tag format."""
    version = VERSION_FILE.read_text(encoding='utf-8').strip()
    if not TAG_PATTERN.fullmatch('v' + version):
        raise ReleaseError(f'the VERSION file holds "{version}": '
                           'it is not a semantic version with a lower case suffix')
    return version


def check_tag(tag, version=None):
    """Fail when `tag` has a bad format or differs from `v` + the version. The version."""
    if not TAG_PATTERN.fullmatch(tag):
        raise ReleaseError(f'invalid release tag: {tag}')
    version = version or read_version()
    if tag != 'v' + version:
        raise ReleaseError(f'tag {tag} differs from v{version} (the VERSION file)')
    return version


def archive_name(version, os_name):
    suffix = 'zip' if os_name == 'windows' else 'tar.gz'
    return f'{PROJECT}_{version}_{os_name}.{suffix}'


def current_os():
    """The archive OS of this machine: linux, darwin or windows."""
    platform = sys.platform
    if platform.startswith('linux'):
        return 'linux'
    if platform == 'darwin':
        return 'darwin'
    if platform == 'win32':
        return 'windows'
    raise ReleaseError(f'no archive for the platform {platform}')


def skipped(path):
    return (path.name in SKIPPED_NAMES or path.suffix in SKIPPED_SUFFIXES
            or any(part in SKIPPED_DIRS for part in path.parts))


def normalize_line_ends(data, ending):
    """The text `data` with each line end replaced by `ending` (LF or CRLF)."""
    return data.replace(b'\r\n', b'\n').replace(b'\n', ending)


def collect(os_name):
    """The entries of the archive of `os_name`: a list of (name, bytes, mode), sorted by name."""
    entries = {}
    launcher = LAUNCHER[os_name]
    if os_name == 'windows':
        entries[launcher] = (normalize_line_ends((CLI / launcher).read_bytes(), b'\r\n'), MODE_PLAIN)
    else:
        entries[launcher] = (normalize_line_ends((CLI / launcher).read_bytes(), b'\n'), MODE_RUN)
    entries['LICENSE'] = ((ROOT / 'LICENSE').read_bytes(), MODE_PLAIN)
    entries['README.md'] = ((ROOT / 'README.md').read_bytes(), MODE_PLAIN)
    entries['lib/autopilot.py'] = ((CLI / 'autopilot.py').read_bytes(), MODE_PLAIN)
    for path in sorted(PACKAGE.rglob('*')):
        relative = path.relative_to(CLI)
        if path.is_file() and not skipped(relative):
            entries['lib/' + relative.as_posix()] = (path.read_bytes(), MODE_PLAIN)
    return [(name, data, mode) for name, (data, mode) in sorted(entries.items())]


def tar_gz_bytes(entries):
    """A repeatable tar.gz: sorted entries, fixed time, owner and modes, gzip time 0."""
    raw = io.BytesIO()
    with gzip.GzipFile(filename='', mode='wb', fileobj=raw, compresslevel=9, mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode='w', format=tarfile.GNU_FORMAT) as tar:
            for name, data, mode in entries:
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mtime = MTIME
                info.mode = mode
                info.uid = info.gid = 0
                info.uname = info.gname = ''
                tar.addfile(info, io.BytesIO(data))
    return raw.getvalue()


def zip_bytes(entries):
    """A repeatable zip: sorted entries, fixed time and modes, the same system field on each OS."""
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data, mode in entries:
            info = zipfile.ZipInfo(name, date_time=STAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (0o100000 | mode) << 16
            archive.writestr(info, data, compresslevel=9)
    return raw.getvalue()


def archive_bytes(os_name):
    entries = collect(os_name)
    return zip_bytes(entries) if os_name == 'windows' else tar_gz_bytes(entries)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def cask_text(version, shas, base_url=DEFAULT_BASE_URL):
    """The text of the Homebrew cask. `shas` maps `darwin` and `linux` to the SHA-256 of the archive."""
    def block(os_name, cask_name):
        url = base_url + '/' + archive_name(RUBY_VERSION, os_name)
        return (f'  on_{cask_name} do\n'
                f'    sha256 "{shas[os_name]}"\n'
                f'    url "{url}"\n'
                '  end\n')

    return ('# This file is generated by scripts/build_release.py. Do not edit it by hand.\n'
            f'cask "{PROJECT}" do\n'
            f'  version "{version}"\n'
            '\n'
            + block('darwin', 'macos') + block('linux', 'linux') +
            '\n'
            f'  name "{PROJECT}"\n'
            '  desc "Takes a task from idea to pull request on the ralphex plan runner"\n'
            f'  homepage "{HOMEPAGE}"\n'
            '\n'
            '  livecheck do\n'
            '    skip "Auto-generated on release."\n'
            '  end\n'
            '\n'
            '  depends_on formula: "python@3"\n'
            '\n'
            f'  binary "{PROJECT}"\n'
            '\n'
            '  zap :not_required\n'
            'end\n')


def inside_folder(target, folder):
    """True when `target` is `folder` or lies below it. The names are compared without case, and an
    existing path by identity (`samefile`), so two names of one folder match on any file system."""
    if target == folder or folder in target.parents:
        return True
    # a name that differs only in case may reach the folder on a case-insensitive file system, also
    # before the folder exists: refuse it on every system (a folder `casks` is no use here)
    folded, reserved = [part.casefold() for part in target.parts], [part.casefold() for part in folder.parts]
    if folded[:len(reserved)] == reserved:
        return True
    if not folder.exists():
        return False
    for candidate in [target] + list(target.parents):
        try:
            if candidate.exists() and os.path.samefile(candidate, folder):
                return True
        except OSError:
            continue
    return False


def build(out, base_url=DEFAULT_BASE_URL):
    """Write the archives, `checksums.txt` and the cask below `out`. The written paths."""
    version = read_version()
    out = Path(out)
    reserved = (ROOT / CASK).parent.resolve()
    paths = [out / archive_name(version, os_name) for os_name in OS_NAMES] + [out / CHECKSUMS, out / CASK]
    root = out.resolve()
    seen = {}
    for path in [out] + paths:
        target = path.resolve()  # follows a symbolic link, so a link into `Casks/` is caught
        if inside_folder(target, reserved):
            raise ReleaseError(f'the output path {path} would write into {reserved}: '
                               'only the release pull request writes the cask of the repository')
        if path != out and root not in target.parents:
            raise ReleaseError(f'the output path {path} leaves the output folder {root}')
        if path != out:
            if target in seen:
                raise ReleaseError(f'the output paths {seen[target]} and {path} are the same file')
            seen[target] = path
            if target.is_file() and target.stat().st_nlink > 1:
                # a hard link shares its data with another path: a write would change that file too
                raise ReleaseError(f'the output path {path} has more than one hard link')
    out.mkdir(parents=True, exist_ok=True)
    written, shas = [], {}
    for os_name in OS_NAMES:
        data = archive_bytes(os_name)
        path = out / archive_name(version, os_name)
        path.write_bytes(data)
        written.append(path)
        shas[os_name] = sha256(data)
    checksums = out / CHECKSUMS
    lines = [(archive_name(version, os_name), shas[os_name]) for os_name in OS_NAMES]
    checksums.write_bytes(''.join(f'{digest}  {name}\n' for name, digest in sorted(lines))
                          .encode('utf-8'))  # bytes: Python 3.9 has no `newline` for write_text
    written.append(checksums)
    cask = out / CASK
    cask.parent.mkdir(parents=True, exist_ok=True)
    cask.write_bytes(cask_text(version, shas, base_url).encode('utf-8'))
    written.append(cask)
    return written


def safe_target(name, dest):
    """The path of the member `name` below `dest`; a ReleaseError for a path that leaves it."""
    posix, windows = PurePosixPath(name), PureWindowsPath(name)
    if (not name or posix.is_absolute() or windows.is_absolute() or windows.drive
            or '..' in posix.parts or '..' in windows.parts):
        raise ReleaseError(f'unsafe member in the archive: {name}')
    target = (dest / name).resolve()
    if dest.resolve() not in target.parents:
        raise ReleaseError(f'unsafe member in the archive: {name}')
    return target


def unpack(archive, dest):
    """Unpack a tar.gz or a zip into the folder `dest` with a check of each member. Python 3.9 has
    no tar `filter`: only plain files go out (no link, no device), each below `dest`. The names."""
    archive, dest = Path(archive), Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    names = []

    def put(name, data, mode):
        target = safe_target(name, dest)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        os.chmod(target, mode & 0o777 or MODE_PLAIN)
        names.append(name)

    if archive.name.endswith('.zip'):
        with zipfile.ZipFile(archive) as zipped:
            for info in zipped.infolist():
                if info.is_dir():
                    continue
                put(info.filename, zipped.read(info), (info.external_attr >> 16) or MODE_PLAIN)
    else:
        with tarfile.open(archive, 'r:gz') as tar:
            for member in tar:
                if member.isdir():
                    continue
                if not member.isfile():
                    raise ReleaseError(f'not a plain file in the archive: {member.name}')
                put(member.name, tar.extractfile(member).read(), member.mode)
    return names


def smoke_env(work):
    """The environment of the smoke run: every home and state path is below the folder `work`."""
    env = {name: value for name, value in os.environ.items()
           if not name.startswith('ORCA_') and name not in SMOKE_REMOVED}
    home = work / 'home'
    for name, parts in (('HOME', ()), ('USERPROFILE', ()), ('CODEX_HOME', ('.codex',)),
                        ('AGROUTER_CONFIG_DIR', ('.config', 'agrouter')),
                        ('RALPHEX_CONFIG_DIR', ('.config', 'ralphex')),
                        ('AUTOPILOT_CONFIG', ('.config', 'autopilot', 'config'))):
        env[name] = str(home.joinpath(*parts))
    env['AUTOPILOT_STATE_DIR'] = str(work / 'state')
    env['AUTOPILOT_MIRROR_FENCE'] = str(work / 'fence')
    env.update(SMOKE_FIXED)
    home.mkdir(parents=True, exist_ok=True)
    return env


def smoke(dist):
    """Unpack the archive of this OS from `dist`, check its files and run `--version`. The line."""
    version = read_version()
    os_name = current_os()
    archive = Path(dist) / archive_name(version, os_name)
    if not archive.is_file():
        raise ReleaseError(f'no archive: {archive}')
    work = Path(tempfile.mkdtemp(prefix='ap-smoke-')).resolve()
    try:
        unpacked = work / 'unpacked'
        names = unpack(archive, unpacked)
        launcher = LAUNCHER[os_name]
        for name in (launcher,) + EXPECTED:
            if name not in names:
                raise ReleaseError(f'{archive.name} has no {name}')
        if any(name.startswith(('plugin/', 'tests/')) for name in names):
            raise ReleaseError(f'{archive.name} holds a plugin or test file')
        if os_name != 'windows' and not os.access(unpacked / launcher, os.X_OK):
            raise ReleaseError(f'{launcher} is not executable')
        done = subprocess.run([str(unpacked / launcher), '--version'], cwd=str(work),
                              env=smoke_env(work), capture_output=True, text=True,
                              timeout=SMOKE_TIMEOUT_S)
        line = done.stdout.strip()
        if done.returncode != 0 or line != f'{PROJECT} {version}':
            raise ReleaseError(f'{launcher} --version gave exit {done.returncode} and '
                               f'"{line}" {done.stderr.strip()}')
        return line
    finally:
        shutil.rmtree(work, ignore_errors=True)  # only the folder that this run made


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    commands = parser.add_subparsers(dest='command', required=True)
    build_parser = commands.add_parser('build', help='write the archives, checksums and the cask')
    build_parser.add_argument('--out', default='dist', help='the output folder (default dist)')
    build_parser.add_argument('--base-url', default=DEFAULT_BASE_URL,
                              help='the URL folder of the archives in the cask')
    tag_parser = commands.add_parser('check-tag', help='check the format and the version of a tag')
    tag_parser.add_argument('tag')
    smoke_parser = commands.add_parser('smoke', help='run the archive of this OS from DIST')
    smoke_parser.add_argument('dist')
    args = parser.parse_args(argv)
    try:
        if args.command == 'build':
            for path in build(args.out, args.base_url):
                print(path)
        elif args.command == 'check-tag':
            print(f'tag {args.tag} is valid for version {check_tag(args.tag)}')
        else:
            print(smoke(args.dist))
    except (ReleaseError, OSError, subprocess.SubprocessError) as error:
        print(f'build_release: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

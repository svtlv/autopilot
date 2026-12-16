"""scripts/build_release.py: the archives, the checksums, the cask, the tag check and the smoke run.

The test builds into new folders from `tempfile.mkdtemp` and deletes only those. It writes no
`Casks/` folder in the repository, no state folder and nothing in the real home: the smoke run
gets its own temporary home and state paths. The version is no constant here: it is the line of
`cli/autopilot_driver/data/VERSION`.
"""
import contextlib
import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the fences of every autopilot test: set first)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import build_release  # noqa: E402

SCRIPT = ROOT / 'scripts' / 'build_release.py'
PACKAGE = ROOT / 'cli' / 'autopilot_driver'
POSIX_OSES = ('linux', 'darwin')


def archive_members(path):
    """name -> (bytes, mode, time) of each file of a tar.gz or a zip, read with no help of the script."""
    found = {}
    if path.name.endswith('.zip'):
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                found[info.filename] = (archive.read(info), (info.external_attr >> 16) & 0o777,
                                        info.date_time)
    else:
        with tarfile.open(path, 'r:gz') as archive:
            for member in archive:
                found[member.name] = (archive.extractfile(member).read(), member.mode & 0o777,
                                      member.mtime)
    return found


def source_files():
    """The files of the driver package that a build holds (no cache file)."""
    return {'lib/' + path.relative_to(ROOT / 'cli').as_posix() for path in PACKAGE.rglob('*')
            if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc'}


class Built(unittest.TestCase):
    """One build for the checks of the content: it is slow to compress, so the class builds once."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='ap-build-test-')).resolve()
        cls.version = build_release.read_version()
        cls.out = cls.tmp / 'first'
        cls.written = build_release.build(cls.out)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def archive(self, os_name):
        return self.out / build_release.archive_name(self.version, os_name)


class Content(Built):
    def test_the_names_and_the_written_files(self):
        self.assertEqual([path.relative_to(self.out).as_posix() for path in self.written], [
            f'autopilot_{self.version}_linux.tar.gz', f'autopilot_{self.version}_darwin.tar.gz',
            f'autopilot_{self.version}_windows.zip', 'checksums.txt', 'Casks/autopilot.rb'])
        for path in self.written:
            self.assertTrue(path.is_file(), path)

    def test_each_archive_holds_the_launcher_the_documents_and_the_driver(self):
        for os_name in build_release.OS_NAMES:
            with self.subTest(os=os_name):
                members = archive_members(self.archive(os_name))
                launcher = 'autopilot.cmd' if os_name == 'windows' else 'autopilot'
                other = 'autopilot' if os_name == 'windows' else 'autopilot.cmd'
                self.assertEqual({name for name in members if '/' not in name},
                                 {launcher, 'LICENSE', 'README.md'})
                self.assertNotIn(other, members)
                self.assertEqual({name for name in members if '/' in name},
                                 source_files() | {'lib/autopilot.py'})
                self.assertEqual(members['lib/autopilot.py'][0],
                                 (ROOT / 'cli/autopilot.py').read_bytes())
                self.assertEqual(members['lib/autopilot_driver/data/VERSION'][0].decode().strip(),
                                 self.version)

    def test_no_cache_plugin_or_test_file_is_inside(self):
        for os_name in build_release.OS_NAMES:
            with self.subTest(os=os_name):
                for name in archive_members(self.archive(os_name)):
                    self.assertNotIn('__pycache__', name)
                    self.assertFalse(name.endswith(('.pyc', '.pyo')), name)
                    self.assertFalse(name.startswith(('plugin/', 'tests/', 'docs/', 'scripts/',
                                                      '.github/', '.')), name)

    def test_the_build_skips_cache_and_system_files(self):
        pkg = Path(tempfile.mkdtemp(prefix='ap-pkg-test-'))
        self.addCleanup(shutil.rmtree, pkg, True)
        (pkg / 'autopilot_driver' / '__pycache__').mkdir(parents=True)
        for name in ('x.py', '__pycache__/x.cpython-313.pyc', 'y.pyo', '.DS_Store'):
            (pkg / 'autopilot_driver' / name).write_bytes(b'x')
        with mock.patch.object(build_release, 'CLI', pkg), \
                mock.patch.object(build_release, 'PACKAGE', pkg / 'autopilot_driver'), \
                mock.patch.object(build_release, 'normalize_line_ends', lambda data, ending: data):
            (pkg / 'autopilot').write_bytes(b'x')
            (pkg / 'autopilot.py').write_bytes(b'x')
            names = [name for name, _, _ in build_release.collect('linux')]
        self.assertIn('lib/autopilot_driver/x.py', names)
        self.assertEqual([name for name in names if name.startswith('lib/autopilot_driver/')],
                         ['lib/autopilot_driver/x.py'])

    def test_the_modes_and_the_times_are_fixed(self):
        for os_name in build_release.OS_NAMES:
            with self.subTest(os=os_name):
                for name, (_, mode, stamp) in archive_members(self.archive(os_name)).items():
                    run = name == 'autopilot' and os_name != 'windows'
                    self.assertEqual(mode, 0o755 if run else 0o644, name)
                    expected = (build_release.STAMP if os_name == 'windows'
                                else build_release.MTIME)
                    self.assertEqual(stamp, expected, name)

    def test_the_owner_of_a_tar_entry_is_fixed_and_the_names_are_sorted(self):
        for os_name in POSIX_OSES:
            with self.subTest(os=os_name), tarfile.open(self.archive(os_name), 'r:gz') as archive:
                members = archive.getmembers()
                self.assertEqual([member.name for member in members],
                                 sorted(member.name for member in members))
                for member in members:
                    self.assertEqual((member.uid, member.gid, member.uname, member.gname),
                                     (0, 0, '', ''))
        with zipfile.ZipFile(self.archive('windows')) as archive:
            names = archive.namelist()
            self.assertEqual(names, sorted(names))
            self.assertEqual({info.create_system for info in archive.infolist()}, {3})

    def test_the_line_ends_of_the_launchers(self):
        for os_name in POSIX_OSES:
            data = archive_members(self.archive(os_name))['autopilot'][0]
            with self.subTest(os=os_name):
                self.assertTrue(data.startswith(b'#!/bin/sh\n'))
                self.assertNotIn(b'\r', data)
        data = archive_members(self.archive('windows'))['autopilot.cmd'][0]
        self.assertIn(b'\r\n', data)
        self.assertEqual(data.count(b'\n'), data.count(b'\r\n'), 'a bare LF in autopilot.cmd')

    def test_the_line_ends_do_not_depend_on_the_checkout(self):
        self.assertEqual(build_release.normalize_line_ends(b'a\r\nb\nc', b'\n'), b'a\nb\nc')
        self.assertEqual(build_release.normalize_line_ends(b'a\r\nb\nc', b'\r\n'),
                         b'a\r\nb\r\nc')


class Repeatable(Built):
    def test_two_builds_give_equal_bytes(self):
        second = self.tmp / 'second'
        build_release.build(second)
        for path in self.written:
            relative = path.relative_to(self.out)
            with self.subTest(file=relative.as_posix()):
                self.assertEqual(path.read_bytes(), (second / relative).read_bytes())

    def test_the_gzip_header_has_no_time_and_no_name(self):
        head = self.archive('linux').read_bytes()[:10]
        self.assertEqual(head[:4], b'\x1f\x8b\x08\x00')  # magic, deflate, no flags: no file name
        self.assertEqual(head[4:8], b'\x00\x00\x00\x00')  # time 0

    def test_a_build_leaves_the_casks_folder_of_the_repository_as_it_was(self):
        casks = ROOT / 'Casks'
        before = {path.name: path.read_bytes() for path in casks.rglob('*') if path.is_file()}
        build_release.build(self.tmp / 'third')
        after = {path.name: path.read_bytes() for path in casks.rglob('*') if path.is_file()}
        self.assertEqual(before, after)

    def test_an_output_folder_that_reaches_the_casks_folder_of_the_repository_is_refused(self):
        casks = ROOT / 'Casks'
        before = {path.name: path.read_bytes() for path in casks.rglob('*') if path.is_file()}
        for out in (ROOT, ROOT / 'dist' / '..', casks.parent / 'Casks' / '..'):
            with self.subTest(out=str(out)):
                with self.assertRaises(build_release.ReleaseError):
                    build_release.build(out)
        after = {path.name: path.read_bytes() for path in casks.rglob('*') if path.is_file()}
        self.assertEqual(before, after)

    def test_a_link_in_the_output_folder_that_reaches_the_casks_folder_is_refused(self):
        casks = ROOT / 'Casks'
        before = {path.name: path.read_bytes() for path in casks.rglob('*') if path.is_file()}
        for name in ('checksums.txt', f'autopilot_{self.version}_linux.tar.gz'):
            with self.subTest(name=name):
                out = Path(tempfile.mkdtemp(dir=self.tmp))
                try:
                    (out / name).symlink_to(casks / 'autopilot.rb')
                except (OSError, NotImplementedError):
                    self.skipTest('no symbolic links on this system')
                with self.assertRaises(build_release.ReleaseError):
                    build_release.build(out)
                self.assertEqual([path.name for path in out.iterdir()], [name])
        after = {path.name: path.read_bytes() for path in casks.rglob('*') if path.is_file()}
        self.assertEqual(before, after)

    def test_a_link_in_the_output_folder_that_leaves_it_is_refused(self):
        target = Path(tempfile.mkdtemp(dir=self.tmp)) / 'other.txt'
        target.write_text('keep', encoding='utf-8')
        out = Path(tempfile.mkdtemp(dir=self.tmp))
        try:
            (out / 'checksums.txt').symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest('no symbolic links on this system')
        with self.assertRaises(build_release.ReleaseError):
            build_release.build(out)
        self.assertEqual(target.read_text(encoding='utf-8'), 'keep')

    def test_two_output_paths_that_resolve_to_one_file_are_refused(self):
        out = Path(tempfile.mkdtemp(dir=self.tmp))
        archive = out / f'autopilot_{self.version}_linux.tar.gz'
        archive.write_text('keep', encoding='utf-8')
        try:
            (out / 'checksums.txt').symlink_to(archive)
        except (OSError, NotImplementedError):
            self.skipTest('no symbolic links on this system')
        with self.assertRaises(build_release.ReleaseError):
            build_release.build(out)
        self.assertEqual(archive.read_text(encoding='utf-8'), 'keep')

    def test_an_output_file_with_a_second_hard_link_is_refused(self):
        other = Path(tempfile.mkdtemp(dir=self.tmp)) / 'other.txt'
        other.write_text('keep', encoding='utf-8')
        out = Path(tempfile.mkdtemp(dir=self.tmp))
        try:
            os.link(other, out / 'checksums.txt')
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest('no hard links on this system')
        with self.assertRaises(build_release.ReleaseError):
            build_release.build(out)
        self.assertEqual(other.read_text(encoding='utf-8'), 'keep')

    def test_another_case_of_the_casks_folder_is_refused(self):
        root = Path(tempfile.mkdtemp(dir=self.tmp))
        (root / 'Casks').mkdir()
        if not (root / 'casks').exists():
            self.skipTest('the file system tells the case of a name apart')
        with mock.patch.object(build_release, 'ROOT', root):
            with self.assertRaises(build_release.ReleaseError):
                build_release.build(root / 'casks')
        self.assertEqual(list((root / 'Casks').iterdir()), [])

    def test_another_case_of_the_casks_folder_is_refused_before_the_folder_exists(self):
        root = Path(tempfile.mkdtemp(dir=self.tmp))
        with mock.patch.object(build_release, 'ROOT', root):
            for name in ('casks', 'CASKS'):
                with self.subTest(name=name):
                    with self.assertRaises(build_release.ReleaseError):
                        build_release.build(root / name)
        self.assertEqual(list(root.iterdir()), [])


class Checksums(Built):
    def test_the_file_has_one_sorted_line_for_each_archive(self):
        lines = (self.out / 'checksums.txt').read_text(encoding='utf-8').splitlines()
        names = [f'autopilot_{self.version}_{os_name}.{suffix}' for os_name, suffix in (
            ('darwin', 'tar.gz'), ('linux', 'tar.gz'), ('windows', 'zip'))]
        self.assertEqual([line.split('  ')[1] for line in lines], names)
        for line in lines:
            with self.subTest(line=line):
                self.assertRegex(line, r'^[0-9a-f]{64}  \S+$')
        self.assertNotIn(b'\r', (self.out / 'checksums.txt').read_bytes())

    def test_each_checksum_is_the_sha256_of_its_archive(self):
        for line in (self.out / 'checksums.txt').read_text(encoding='utf-8').splitlines():
            digest, name = line.split('  ')
            with self.subTest(file=name):
                self.assertEqual(digest, hashlib.sha256((self.out / name).read_bytes()).hexdigest())


class Cask(Built):
    def cask(self):
        return (self.out / 'Casks/autopilot.rb').read_text(encoding='utf-8')

    def test_the_cask_holds_the_version_the_checksums_and_the_rules(self):
        text = self.cask()
        self.assertIn(f'version "{self.version}"', text)
        for os_name, block in (('darwin', 'on_macos'), ('linux', 'on_linux')):
            digest = hashlib.sha256(self.archive(os_name).read_bytes()).hexdigest()
            with self.subTest(os=os_name):
                self.assertIn(f'  {block} do\n    sha256 "{digest}"\n    url "', text)
                self.assertIn(f'/autopilot_#{{version}}_{os_name}.tar.gz"\n  end\n', text)
        self.assertNotIn('windows', text)
        self.assertEqual(text.count('on_macos'), 1)
        self.assertEqual(text.count('on_linux'), 1)
        for line in ('depends_on formula: "python@3"', 'binary "autopilot"', 'zap :not_required',
                     'livecheck do\n    skip '):
            self.assertIn(line, text)
        self.assertIn('url "https://github.com/svtlv/autopilot/releases/download/v#{version}/',
                      text)

    def test_the_base_url_changes_the_urls_only(self):
        other = self.tmp / 'file-url'
        build_release.build(other, base_url='file:///tmp/folder')
        text = (other / 'Casks/autopilot.rb').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r'url "([^"]+)"', text), [
            'file:///tmp/folder/autopilot_#{version}_darwin.tar.gz',
            'file:///tmp/folder/autopilot_#{version}_linux.tar.gz'])
        self.assertNotIn('github.com/svtlv/autopilot/releases', text)
        self.assertEqual(text.replace('file:///tmp/folder', 'X'),
                         self.cask().replace(build_release.DEFAULT_BASE_URL, 'X'))

    def test_the_base_url_comes_from_the_command_line(self):
        other = self.tmp / 'file-url-cli'
        with contextlib.redirect_stdout(io.StringIO()):
            code = build_release.main(['build', '--out', str(other), '--base-url', 'file:///x'])
        self.assertEqual(code, 0)
        self.assertIn('url "file:///x/autopilot_#{version}_darwin.tar.gz"',
                      (other / 'Casks/autopilot.rb').read_text(encoding='utf-8'))

    @unittest.skipUnless(shutil.which('ruby'), 'no ruby on this machine')
    def test_the_cask_is_valid_ruby(self):
        done = subprocess.run([shutil.which('ruby'), '-c', str(self.out / 'Casks/autopilot.rb')],
                              capture_output=True, text=True, cwd=str(self.tmp), timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)


class Tag(unittest.TestCase):
    def test_a_valid_tag_passes(self):
        version = build_release.read_version()
        self.assertEqual(build_release.check_tag('v' + version), version)
        self.assertEqual(build_release.check_tag('v12.3.4', '12.3.4'), '12.3.4')
        self.assertEqual(build_release.check_tag('v1.0.0-rc.1', '1.0.0-rc.1'), '1.0.0-rc.1')

    def test_a_bad_format_fails(self):
        for tag in ('1.0.0', 'v1.0', 'v01.0.0', 'v1.0.0-RC1', 'v1.0.0-', 'v1.0.0+build', 'v1.0.0.0',
                    'vx', '', 'v1.0.0\n'):
            with self.subTest(tag=tag), self.assertRaisesRegex(build_release.ReleaseError, 'invalid'):
                build_release.check_tag(tag, '1.0.0')

    def test_a_tag_that_differs_from_the_version_file_fails(self):
        with self.assertRaisesRegex(build_release.ReleaseError, 'differs'):
            build_release.check_tag('v9.9.9')
        with self.assertRaisesRegex(build_release.ReleaseError, 'differs'):
            build_release.check_tag('v1.0.0', '1.0.0-rc.1')

    def test_the_command_exits_1_with_a_message_and_0_for_a_good_tag(self):
        bad = subprocess.run([sys.executable, str(SCRIPT), 'check-tag', 'v1.0'],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(bad.returncode, 1)
        self.assertIn('invalid release tag: v1.0', bad.stderr)
        good = subprocess.run([sys.executable, str(SCRIPT), 'check-tag',
                               'v' + build_release.read_version()],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(good.returncode, 0, good.stderr)

    def test_a_bad_version_file_fails_the_build(self):
        tmp = Path(tempfile.mkdtemp(prefix='ap-version-test-'))
        try:
            for text, ok in (('1.0\n', False), ('1.0.0-RC\n', False), ('2.0.0-rc.1\n', True)):
                path = tmp / 'VERSION'
                path.write_text(text, encoding='utf-8')
                with self.subTest(text=text), mock.patch.object(build_release, 'VERSION_FILE', path):
                    if ok:
                        self.assertEqual(build_release.read_version(), text.strip())
                        self.assertEqual(build_release.archive_name(text.strip(), 'windows'),
                                         'autopilot_2.0.0-rc.1_windows.zip')
                    else:
                        with self.assertRaises(build_release.ReleaseError):
                            build_release.read_version()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class Unpack(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-unpack-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dest = self.tmp / 'dest'

    def tar_with(self, *members):
        path = self.tmp / 'bad.tar.gz'
        with tarfile.open(path, 'w:gz') as archive:
            for info, data in members:
                archive.addfile(info, io.BytesIO(data) if data is not None else None)
        return path

    @staticmethod
    def file_info(name, data=b'x'):
        info = tarfile.TarInfo(name)
        info.size = len(data)
        return info, data

    def test_a_member_outside_the_folder_is_refused(self):
        for name in ('../evil', 'a/../../evil', '/abs/evil', '..\\evil', 'C:\\evil'):
            with self.subTest(name=name):
                path = self.tar_with(self.file_info(name))
                with self.assertRaisesRegex(build_release.ReleaseError, 'unsafe member'):
                    build_release.unpack(path, self.dest)
                self.assertFalse((self.tmp / 'evil').exists())
        path = self.tmp / 'bad.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('../evil', b'x')
        with self.assertRaisesRegex(build_release.ReleaseError, 'unsafe member'):
            build_release.unpack(path, self.dest)
        self.assertFalse((self.tmp / 'evil').exists())

    def test_a_link_is_refused(self):
        info = tarfile.TarInfo('link')
        info.type = tarfile.SYMTYPE
        info.linkname = '/etc/passwd'
        with self.assertRaisesRegex(build_release.ReleaseError, 'not a plain file'):
            build_release.unpack(self.tar_with((info, None)), self.dest)
        self.assertFalse((self.dest / 'link').exists())

    def test_a_good_archive_unpacks_with_its_modes(self):
        entries = [('b/c.txt', b'two', 0o644), ('run', b'#!/bin/sh\n', 0o755)]
        for suffix, data in (('tar.gz', build_release.tar_gz_bytes(entries)),
                             ('zip', build_release.zip_bytes(entries))):
            path = self.tmp / f'good.{suffix}'
            path.write_bytes(data)
            dest = self.tmp / f'dest-{suffix}'
            with self.subTest(kind=suffix):
                self.assertEqual(build_release.unpack(path, dest), ['b/c.txt', 'run'])
                self.assertEqual((dest / 'b/c.txt').read_bytes(), b'two')
                if os.name != 'nt':
                    self.assertTrue(os.access(dest / 'run', os.X_OK))


class CurrentOs(unittest.TestCase):
    def test_each_platform_maps_to_its_archive_os(self):
        for platform, expected in (('linux', 'linux'), ('darwin', 'darwin'), ('win32', 'windows')):
            with self.subTest(platform=platform), mock.patch.object(sys, 'platform', platform):
                self.assertEqual(build_release.current_os(), expected)

    def test_another_platform_has_no_archive(self):
        for platform in ('cygwin', 'freebsd14'):
            with self.subTest(platform=platform), mock.patch.object(sys, 'platform', platform):
                with self.assertRaisesRegex(build_release.ReleaseError, 'no archive'):
                    build_release.current_os()


class Smoke(Built):
    def test_the_archive_of_this_os_unpacks_and_prints_the_version(self):
        line = build_release.smoke(self.out)
        self.assertEqual(line, f'autopilot {self.version}')

    def test_the_command_prints_the_line(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = build_release.main(['smoke', str(self.out)])
        self.assertEqual((code, out.getvalue()), (0, f'autopilot {self.version}\n'))

    def test_the_run_removes_only_its_own_folder(self):
        made = []
        real = tempfile.mkdtemp

        def record(*args, **kwargs):
            made.append(real(*args, **kwargs))
            return made[-1]

        with mock.patch.object(tempfile, 'mkdtemp', record):
            build_release.smoke(self.out)
        self.assertEqual(len(made), 1)
        self.assertFalse(Path(made[0]).exists())
        self.assertTrue(self.out.is_dir())
        self.assertTrue(self.archive(build_release.current_os()).is_file())

    def test_a_missing_archive_fails(self):
        empty = self.tmp / 'empty'
        empty.mkdir()
        with self.assertRaisesRegex(build_release.ReleaseError, 'no archive'):
            build_release.smoke(empty)

    def test_an_archive_without_a_needed_file_fails(self):
        os_name = build_release.current_os()
        dist = self.tmp / 'short'
        dist.mkdir()
        entries = [entry for entry in build_release.collect(os_name) if entry[0] != 'README.md']
        data = (build_release.zip_bytes(entries) if os_name == 'windows'
                else build_release.tar_gz_bytes(entries))
        (dist / build_release.archive_name(self.version, os_name)).write_bytes(data)
        with self.assertRaisesRegex(build_release.ReleaseError, 'has no README.md'):
            build_release.smoke(dist)

    def bad_dist(self, name, entries):
        os_name = build_release.current_os()
        dist = self.tmp / name
        dist.mkdir()
        data = (build_release.zip_bytes(entries) if os_name == 'windows'
                else build_release.tar_gz_bytes(entries))
        (dist / build_release.archive_name(self.version, os_name)).write_bytes(data)
        return dist

    def test_an_archive_with_a_plugin_file_fails(self):
        entries = build_release.collect(build_release.current_os()) + [('plugin/x', b'x', 0o644)]
        with self.assertRaisesRegex(build_release.ReleaseError, 'plugin or test file'):
            build_release.smoke(self.bad_dist('plugin', entries))

    @unittest.skipIf(os.name == 'nt', 'a Windows launcher has no exec bit')
    def test_a_launcher_that_is_not_executable_fails(self):
        launcher = build_release.LAUNCHER[build_release.current_os()]
        entries = [(name, data, 0o644 if name == launcher else mode)
                   for name, data, mode in build_release.collect(build_release.current_os())]
        with self.assertRaisesRegex(build_release.ReleaseError, 'not executable'):
            build_release.smoke(self.bad_dist('plain', entries))

    @unittest.skipIf(os.name == 'nt', 'the fake launcher is a shell script')
    def test_a_wrong_version_line_or_exit_code_fails(self):
        launcher = build_release.LAUNCHER[build_release.current_os()]
        for body in (b'#!/bin/sh\necho autopilot 0.0.0\n', b'#!/bin/sh\nexit 3\n'):
            entries = [(name, body if name == launcher else data, mode)
                       for name, data, mode in build_release.collect(build_release.current_os())]
            with self.subTest(body=body):
                with self.assertRaisesRegex(build_release.ReleaseError, 'gave exit'):
                    build_release.smoke(self.bad_dist('bad-' + str(len(body)), entries))

    def test_the_command_fails_with_exit_1_on_a_timeout(self):
        err = io.StringIO()
        timeout = subprocess.TimeoutExpired('x', 1)
        with mock.patch.object(subprocess, 'run', side_effect=timeout), \
                contextlib.redirect_stderr(err):
            code = build_release.main(['smoke', str(self.out)])
        self.assertEqual(code, 1)

    def test_an_archive_of_another_version_is_not_used(self):
        with mock.patch.object(build_release, 'read_version', return_value='9.9.9'):
            with self.assertRaisesRegex(build_release.ReleaseError, 'no archive'):
                build_release.smoke(self.out)

    def test_the_environment_is_isolated(self):
        work = self.tmp / 'env'
        work.mkdir()
        with mock.patch.dict(os.environ, {'ORCA_AGENT_SESSION_ID': 'x', 'PYTHONPATH': '/x',
                                          'AUTOPILOT_DRIVER_DIR': '/y', 'AUTOPILOT_WAKE': 'type',
                                          'CLAUDE_CONFIG_DIR': '/z', 'AUTOPILOT_SESSION': 's'}):
            env = build_release.smoke_env(work)
        self.assertFalse([name for name in env if name.startswith('ORCA_')])
        for name in ('PYTHONPATH', 'AUTOPILOT_DRIVER_DIR', 'CLAUDE_CONFIG_DIR', 'AUTOPILOT_SESSION'):
            self.assertNotIn(name, env)
        for name in ('HOME', 'USERPROFILE', 'CODEX_HOME', 'AGROUTER_CONFIG_DIR',
                     'RALPHEX_CONFIG_DIR', 'AUTOPILOT_CONFIG', 'AUTOPILOT_STATE_DIR',
                     'AUTOPILOT_MIRROR_FENCE'):
            with self.subTest(name=name):
                self.assertIn(work, Path(env[name]).parents)
        self.assertEqual((env['AUTOPILOT_WATCHDOG'], env['AUTOPILOT_NET_CHECK'],
                          env['AUTOPILOT_WAKE']), ('off', 'on', 'off'))
        self.assertEqual(env['PYTHONUTF8'], '1')


if __name__ == '__main__':
    unittest.main()

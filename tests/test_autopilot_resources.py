"""The data files of the CLI (`resources`, `cli/autopilot_driver/data/`) and the rule that the driver
reads no file of `plugin/` (Story 7).

Every folder comes from `tempfile.mkdtemp`. No test here writes the state folder of a user, a flow
file or another worktree.
"""
import argparse
import ast
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import common, decidejob, resources, templates  # noqa: E402
from test_autopilot_layout import PLUGIN_NAME_ALLOWED  # noqa: E402  (one list of exceptions)

PACKAGE = ROOT / 'cli/autopilot_driver'
DATA = PACKAGE / 'data'
ASSETS = ('codex-agrouter.cmd', 'codex-agrouter.py', 'codex-agrouter.sh')
# a path of the plugin as a string of the driver: `plugin`, or a path that has the folder `plugin`
PLUGIN_PATH = re.compile(r'(^|[\\/])plugin([\\/]|$)')


class TempCase(unittest.TestCase):
    """A test with temporary folders; they go at its end, and the current folder comes back first
    (Windows cannot remove the current folder)."""

    def setUp(self):
        self.folders, self.start = [], os.getcwd()
        self.addCleanup(self.clean)

    def clean(self):
        os.chdir(self.start)
        for folder in self.folders:
            shutil.rmtree(folder, True)

    def temp(self):
        """A new empty folder from mkdtemp."""
        path = Path(tempfile.mkdtemp(prefix='ap-resources-')).resolve()
        self.folders.append(path)
        return path


class Data(TempCase):
    """Each data file is in the package of the driver, and `resources` finds it."""

    def test_the_data_folder_is_in_the_package_of_the_driver(self):
        self.assertEqual(resources.DATA, DATA)
        for name in ('decision-model.md', 'design-format.md', 'VERSION', 'fixed-models.json'):
            with self.subTest(name=name):
                self.assertTrue((DATA / name).is_file())
        for name in ASSETS:
            with self.subTest(asset=name):
                self.assertEqual(resources.asset(name), DATA / 'assets' / name)
                self.assertTrue(resources.asset(name).is_file())

    def test_the_files_left_the_plugin(self):
        skills = ROOT / 'plugin/skills'
        self.assertFalse((skills / 'autopilot-design/references').exists())
        self.assertFalse((skills / 'autopilot-setup/assets').exists())

    def test_read_text_gives_the_file_and_a_missing_file_is_an_error(self):
        self.assertEqual(resources.read_text('decision-model.md'),
                         (DATA / 'decision-model.md').read_text(encoding='utf-8'))
        with self.assertRaises(OSError):
            resources.read_text('no-such-file.md')

    def test_the_paths_follow_the_data_folder(self):
        folder = self.temp()
        with mock.patch.object(resources, 'DATA', folder):
            self.assertEqual(resources.asset('a.sh'), folder / 'assets' / 'a.sh')
            (folder / 'x.md').write_text('text\n', encoding='utf-8')
            self.assertEqual(resources.read_text('x.md'), 'text\n')

    def test_the_cli_version_is_the_line_of_the_version_file(self):
        self.assertEqual(resources.cli_version(),
                         (DATA / 'VERSION').read_text(encoding='utf-8').strip())
        folder = self.temp()
        with mock.patch.object(resources, 'DATA', folder):
            self.assertIsNone(resources.cli_version())  # no file
            for text, expected in (('2.3.4\n', '2.3.4'), ('2.3.4\r\n', '2.3.4'), ('1.0\n', None),
                                   ('v1.0.0\n', None), ('', None), ('1.0.0 beta\n', None)):
                with self.subTest(text=text):
                    (folder / 'VERSION').write_bytes(text.encode('utf-8'))
                    self.assertEqual(resources.cli_version(), expected)

    def test_a_data_text_holds_no_secret(self):
        for name in ('decision-model.md', 'design-format.md'):
            with self.subTest(name=name):
                self.assertIsNone(decidejob.secret_in(resources.read_text(name)))


class NoPlugin(unittest.TestCase):
    """The driver reads no file of `plugin/`."""

    def modules(self):
        return sorted(path for path in PACKAGE.rglob('*.py')
                      if path.relative_to(PACKAGE).parts[0] != 'data')

    def test_there_is_no_bridge_module(self):
        self.assertFalse((PACKAGE / 'bridge.py').exists())
        for path in self.modules():
            with self.subTest(module=path.name):
                tree = ast.parse(path.read_text(encoding='utf-8'), str(path))
                for node in ast.walk(tree):
                    names = ([alias.name for alias in node.names]
                             if isinstance(node, (ast.Import, ast.ImportFrom)) else [])
                    if isinstance(node, ast.ImportFrom):
                        names.append(node.module or '')
                    self.assertNotIn('bridge', [n.split('.')[-1] for n in names])

    def test_no_module_names_the_plugin_folder_as_a_path(self):
        """A string constant (a docstring is no path) that is `plugin` or has a `plugin` folder."""
        for path in self.modules():
            tree = ast.parse(path.read_text(encoding='utf-8'), str(path))
            docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                          if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                               ast.AsyncFunctionDef))
                          and node.body and isinstance(node.body[0], ast.Expr)
                          and isinstance(node.body[0].value, ast.Constant)}
            with self.subTest(module=path.name):
                found = [node.value for node in ast.walk(tree)
                         if isinstance(node, ast.Constant) and isinstance(node.value, str)
                         and id(node) not in docstrings and PLUGIN_PATH.search(node.value)
                         and (path.stem, node.value) not in PLUGIN_NAME_ALLOWED]
                self.assertEqual(found, [])

    def test_a_copy_of_the_data_folder_alone_gives_the_driver_its_text(self):
        """Each reader of a data file goes through `resources.DATA`: a copy of the folder is enough."""
        copy = self.copy_of_data()
        with mock.patch.object(resources, 'DATA', copy):
            text = decidejob.build_job('d1', 'flow-1', 'design-format', {'file': 'epic.md'}, 'x', [],
                                       '/state/result.json')
        self.assertIn(resources.read_text('decision-model.md').rstrip()[:200], text)
        self.assertIn('## The Design Format', text)

    def copy_of_data(self):
        copy = Path(tempfile.mkdtemp(prefix='ap-resources-')).resolve() / 'data'
        self.addCleanup(lambda: shutil.rmtree(copy.parent, True))
        shutil.copytree(DATA, copy)
        return copy


class Wrapper(TempCase):
    """`write_wrapper` copies the wrapper templates of the data folder, with the docs of the
    repository."""

    DOCS, DOC_DIRS = ['README.md'], ['docs']

    def asset(self, name):
        return resources.asset(name).read_text(encoding='utf-8')

    def expected(self, name):
        """The asset with its placeholders replaced, built here and not by the driver."""
        text = self.asset(name)
        if name.endswith('.sh'):
            text = text.replace('__DOCS__', "  'README.md'").replace('__DOC_DIRS__', "  'docs'")
        elif name.endswith('.py'):
            text = text.replace('DOCS = []', "DOCS = ['README.md']", 1) \
                       .replace('DOC_DIRS = []', "DOC_DIRS = ['docs']", 1)
        else:
            text = text.replace('\r\n', '\n').replace('\n', '\r\n')  # a .cmd file has CRLF
        return text.encode('utf-8')

    def write(self, windows):
        """Write the wrapper into a new folder; the files that it names."""
        folder = self.temp()
        os.chdir(folder)  # it writes `.ralphex/scripts` into the current folder
        args = argparse.Namespace(docs=self.DOCS, doc_dirs=self.DOC_DIRS, windows=windows,
                                  force=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            templates.write_wrapper(args)
        found = json.loads(out.getvalue())
        self.assertTrue(found['ok'])
        os.chdir(self.start)
        return folder, found

    def test_the_windows_files_are_the_rendered_assets(self):
        folder, found = self.write(windows=True)
        # the paths are relative to the repository, with `/` on each system
        self.assertEqual(found['files'], ['.ralphex/scripts/codex-agrouter.cmd',
                                          '.ralphex/scripts/codex-agrouter.py'])
        for name in ('codex-agrouter.cmd', 'codex-agrouter.py'):
            with self.subTest(name=name):
                written = (folder / '.ralphex/scripts' / name).read_bytes()
                self.assertEqual(written, self.expected(name))
                self.assertNotIn(b'__DOC', written)
        self.assertIn(b'\r\n', self.expected('codex-agrouter.cmd'))

    @unittest.skipIf(common.WINDOWS, 'the shell wrapper is the file of the other systems')
    def test_the_shell_file_is_the_rendered_asset(self):
        folder, found = self.write(windows=False)
        self.assertEqual(found['codex_command'], '.ralphex/scripts/codex-agrouter.sh')
        path = folder / '.ralphex/scripts/codex-agrouter.sh'
        self.assertEqual(path.read_bytes(), self.expected('codex-agrouter.sh'))
        self.assertTrue(os.access(path, os.X_OK))
        self.assertNotIn(b'__DOC', path.read_bytes())

    def test_the_wrapper_reads_its_assets_from_the_data_folder(self):
        folder = self.temp()
        os.chdir(folder)
        args = argparse.Namespace(docs=[], doc_dirs=[], windows=True, force=False)
        with mock.patch.object(resources, 'DATA', folder / 'no-data'), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(FileNotFoundError):
            templates.write_wrapper(args)
        self.assertFalse((folder / '.ralphex/scripts/codex-agrouter.cmd').exists())


if __name__ == '__main__':
    unittest.main()

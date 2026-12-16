"""scripts/trace_home_reads.py: the hook, and the script over a tiny fake test folder."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import trace_home_reads  # noqa: E402

SCRIPT = ROOT / 'scripts' / 'trace_home_reads.py'
# a fake test file: it reads one file below the home folder of the process (HOME of the run)
READER = '''
import unittest
from pathlib import Path

class Reader(unittest.TestCase):
    def test_read(self):
        Path(Path.home(), 'secret.txt').read_text()
'''
CLEAN = '''
import unittest

class Clean(unittest.TestCase):
    def test_nothing(self):
        self.assertTrue(True)
'''


class Folders(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.mkdtemp(prefix='ap-trace-test-'))
        self.addCleanup(shutil.rmtree, self.temp, True)

    def folder(self, name):
        path = self.temp / name
        path.mkdir()
        return path


class Hook(Folders):
    """A child Python with the hook; the fake real home is a folder of this test."""

    def setUp(self):
        super().setUp()
        self.home = self.folder('realhome')
        (self.home / 'secret.txt').write_text('x')
        (self.home / 'checkout').mkdir()
        (self.home / 'checkout' / 'code.txt').write_text('x')
        self.count = 0

    def trace(self, code, home=None, skip=(), extra=''):
        self.count += 1
        hook, log = self.folder(f'hook{self.count}'), self.temp / f'trace{self.count}.log'
        env = dict(os.environ, **trace_home_reads.install(hook, log, home or self.home, skip))
        env['PYTHONPATH'] += extra
        done = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True,
                              text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return trace_home_reads.read_log(log), done.stdout

    def test_a_read_below_the_home_is_logged(self):
        (count, hits), _ = self.trace(f'open({str(self.home / "secret.txt")!r}).read()')
        self.assertEqual(count, 1)
        self.assertEqual([(h[0], h[1]) for h in hits], [(str(self.home / 'secret.txt'), 'r')])

    def test_a_relative_path_and_a_descriptor_open_are_logged(self):
        code = (f'import os; os.chdir({str(self.home)!r}); open("secret.txt").read();'
                'os.close(os.open("secret.txt", os.O_RDONLY))')
        (_, hits), _ = self.trace(code)
        self.assertEqual([h[0] for h in hits], ['secret.txt', 'secret.txt'])
        self.assertEqual(len({h[1] for h in hits}), 2)

    def test_the_checkout_is_not_logged(self):
        elsewhere = self.folder('elsewhere')
        (elsewhere / 'file.txt').write_text('x')
        code = (f'open({str(self.home / "checkout" / "code.txt")!r}).read();'
                f'open({str(elsewhere / "file.txt")!r}).read()')
        (_, hits), _ = self.trace(code, skip=[self.home / 'checkout'])
        self.assertEqual(hits, [])
        (_, hits), _ = self.trace(code)  # with no exclusion, the checkout file is a hit
        self.assertEqual([Path(h[0]).name for h in hits], ['code.txt'])

    def test_a_python_module_is_not_logged(self):
        module = Path(json.__file__)
        home = Path(sys.base_prefix)  # a home that is the Python install (never the root folder)
        (_, hits), _ = self.trace(f'import json; open({str(module)!r}).read()', home=home)
        self.assertNotIn(str(module), [h[0] for h in hits])

    def test_the_hook_chains_to_another_sitecustomize(self):
        other = self.folder('other')
        (other / 'sitecustomize.py').write_text('import builtins; builtins.CHAINED = 1\n')
        (count, _), out = self.trace('print(CHAINED)', extra=os.pathsep + str(other))
        self.assertEqual(out.strip(), '1')
        self.assertEqual(count, 1)

    def test_a_trace_inside_a_trace_does_not_loop(self):
        # the unit run of the trace runs this file, so an outer hook is already on PYTHONPATH
        outer = self.folder('outer')
        outer_env = trace_home_reads.install(outer, self.temp / 'outer.log', self.home)
        (count, hits), _ = self.trace(f'open({str(self.home / "secret.txt")!r}).read()',
                                      extra=os.pathsep + outer_env['PYTHONPATH'])
        self.assertEqual((count, len(hits)), (1, 1))


class Script(Folders):
    """The script over a fake test folder, with a fake home folder as HOME."""

    def run_script(self, source):
        tests, home = self.folder('tests'), self.folder('home')
        (home / 'secret.txt').write_text('x')
        (tests / 'test_fake.py').write_text(textwrap.dedent(source), encoding='utf-8')
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
                   TMPDIR=str(self.temp), TEMP=str(self.temp), TMP=str(self.temp))
        done = subprocess.run([sys.executable, str(SCRIPT), '--tests', str(tests), '--jobs', '1'],
                              env=env, capture_output=True, text=True, timeout=120)
        return done, home

    def test_a_read_of_the_home_fails_the_run(self):
        done, home = self.run_script(READER)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(f'HIT {home / "secret.txt"}', done.stdout)

    def test_a_failing_test_without_a_read_fails_the_run(self):
        done, _ = self.run_script('''
            import unittest

            class Broken(unittest.TestCase):
                def test_fail(self):
                    self.fail('on purpose')
            ''')
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn('HIT ', done.stdout)

    def test_a_clean_run_passes(self):
        done, _ = self.run_script(CLEAN)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('0 reads below the real home', done.stdout)


if __name__ == '__main__':
    unittest.main()

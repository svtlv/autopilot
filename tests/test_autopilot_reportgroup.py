"""The flows whose reports belong together (`flowgroup`), and the text of `report --text` and `--group`
(`reportgroup`).

Each test writes the records of its flows into its own temporary state folder. Git is a fake that
gives no answer, and no test starts a process. The times are hours before NOW.
"""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
from autopilot_driver import (  # noqa: E402
    cli, common, conductlaunch, conductrec, flowgroup, flows, mirror, reportgroup, reportlaunch,
    reportmodel)

A, B, C, D = (f'flow-20260101-00000{n}-abcd' for n in range(4))
NOW, HOUR = 1_800_000_000, 3600
HEAD = '# Autopilot report: '
PARSER = argparse.ArgumentParser()  # of this command only: the one of the CLI takes long to make
reportgroup.add_parser(PARSER.add_subparsers())


def ago(hours):
    return NOW - hours * HOUR


class GroupCase(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-reportgroup-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.state, self.repo = self.tmp / 'state', self.tmp / 'repo'
        self.git_dir = self.repo / '.git'
        self.git_dir.mkdir(parents=True)
        self.calls = []
        for patcher in (
                mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.state)}),
                mock.patch.object(common, 'now', lambda: NOW),
                mock.patch.object(common, 'git_common_dir', self.common_dir),
                mock.patch.object(common, 'run_quiet', self.program)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def common_dir(self, cwd=None):
        return self.git_dir if cwd == str(self.repo) else None

    def program(self, argv, **_):
        self.calls.append(argv)
        return 128, ''

    def folder(self, flow):
        return self.state / 'flows' / flow

    def add(self, flow, start, end=None, state='done', **fields):
        """A flow of the repository with the task `task <last digit>`. end: its recorded end."""
        at = end and ago(end)
        ends = {'done': {'done_at': at}, 'stopped': {'stop': {'stopped': at}},
                'paused': {'halt': {'t': at}}}
        common.write_json(self.folder(flow) / 'flow.json', {
            'flow': flow, 'kind': 'simple', 'state': state, 'task': f'task {flow[-6]}',
            'repo': str(self.repo), 'git_dir': str(self.git_dir), 'created': ago(start),
            **ends.get(state, {}), **fields})

    def session(self, flow, start, last, name=None, **state):
        """A run session of the flow that wrote last at this time."""
        folder = self.state / 'sessions' / (name or f's-{flow}')
        common.write_json(folder / 'session.json', {
            'flow': flow, 'kind': 'run', 'target': 'p.md', 'created': ago(start),
            'repo': str(self.repo)})
        common.write_json(folder / 'state.json', {
            'status': 'failed', 'updated': ago(last), 'ended': ago(last), **state})
        return folder

    def group(self, flow):
        return [s.flow for s in flowgroup.members(flow)]

    def running(self, flow):
        return [s.flow for s in flowgroup.members(flow) if s.runs]

    def whole(self, flow):
        return flowgroup.is_whole(flow, flowgroup.members(flow))

    def command(self, *argv):
        out = io.StringIO()
        args = PARSER.parse_args(['report', *argv])
        with contextlib.redirect_stdout(out):
            args.fn(args)
        return out.getvalue()

    def titles(self, *argv):
        """The titles of the reports that the command prints."""
        return [line[len(HEAD):] for line in self.command(*argv).splitlines()
                if line.startswith(HEAD)]


class Group(GroupCase):
    def test_flows_that_overlap_are_one_group_also_after_a_report(self):
        self.add(B, 4, 1)
        self.add(A, 5, 3, reported=ago(3))
        self.assertEqual((self.group(A), self.group(B)), ([A, B], [A, B]))
        self.assertTrue(self.whole(A) and self.whole(B))
        self.assertEqual(self.titles('--flow', B, '--group'), ['task 0', 'task 1'])
        self.assertEqual(self.titles('--flow', B, '--text'), ['task 1'])
        self.assertEqual(reportgroup.text(B), self.command('--flow', B, '--group'))

    def test_flows_that_do_not_overlap_give_one_report(self):
        self.add(A, 5, 3)
        self.add(B, 3, 1)  # it starts in the second in which the other one ends
        self.assertEqual((self.group(A), self.group(B)), ([A], [B]))
        self.assertFalse(self.whole(B))
        for option in ('--group', '--text'):
            self.assertEqual(self.titles('--flow', B, option), ['task 1'])
        self.assertEqual(reportgroup.text(B), self.command('--flow', B, '--text'))

    def test_a_third_flow_links_two(self):
        self.add(A, 9, 6)
        self.add(B, 7, 3)
        self.add(C, 4, 2)
        self.add(D, 1, 0.5)
        for flow in (A, B, C):
            self.assertEqual(self.group(flow), [A, B, C])
        self.assertEqual(self.group(D), [D])

    def test_a_stale_flow_with_no_end_does_not_join_two_groups(self):
        self.add(A, 200, 190)
        self.add(B, 195, state='active', steps={'1': {'state': 'running'}}, workers={
            'driver': {'state': 'active', 'claimed': ago(195), 'renewed': ago(188)}})
        self.session(B, 194, 185)
        common.write_json(self.folder(B) / 'watcher.json', {'started': ago(3), 'ended': ago(1)})
        self.add(C, 5, 1)
        self.assertEqual((self.group(A), self.group(C)), ([A, B], [C]))
        self.assertEqual(self.running(A), [])  # its work is left, but nobody did any for a day
        [_, stale] = flowgroup.members(A)
        self.assertEqual(stale.end, ago(185))

    def test_a_flow_with_no_saved_time_joins_no_group(self):
        self.add(A, 5, 1)
        self.add(B, 4, state='active')  # no claim and no session
        self.add(C, 4)  # an older version saved no end
        self.assertEqual(self.group(A), [A])
        self.assertEqual((self.group(B), self.group(C)), ([B], [C]))
        self.assertEqual(self.titles('--flow', C, '--group'), ['task 2'])

    def test_a_flow_of_another_repository_is_in_no_group(self):
        self.add(A, 5, 1)
        self.add(B, 4, 2, git_dir=str(self.tmp / 'other' / '.git'))
        self.add(C, 4, 2, git_dir=None, repo=str(self.repo))  # an older record: only its checkout
        self.assertEqual(self.group(A), [A, C])

    def test_a_stopped_a_paused_and_an_incomplete_flow_get_their_report(self):
        self.add(A, 5, 3, state='stopped')
        self.add(B, 4, 1, result='incomplete')
        self.add(C, 3, 1, state='paused')
        text = self.command('--flow', B, '--group')
        self.assertEqual([line.split(' · ')[0] for line in text.splitlines()
                          if line.startswith('**Result:** ')],
                         [f'**Result:** {word}' for word in ('stopped', 'failed', 'paused')])
        self.assertEqual(text.count('\n\n---\n\n# '), 2)
        self.assertNotIn('Still running', text)


    def explained(self, flow, text, **record):
        """The saved explanation of the first end of the flow."""
        common.atomic_write(self.folder(flow) / reportmodel.TEXT, text)
        with flows.edit_flow(flow) as info:
            info.update(ends=1, explanation={
                'end': 1, 'session': f'report-{flow}', 'state': 'saved', 'reason': None, 'commit': 'a' * 40,
                'started': ago(1), 'route': {'model': 'opus', 'effort': None, 'source': 'agrouter',
                                             'fail': None}, **record})

    def test_each_report_keeps_the_explanation_of_its_flow_and_starts_no_model(self):
        self.add(A, 5, 1)
        self.add(B, 4, 2)
        self.add(C, 3, 2)
        self.explained(A, 'The text of A.\n')
        self.explained(B, 'The text of B.\n', commit='b' * 40)
        with mock.patch.dict(os.environ), mock.patch.object(reportlaunch, 'new_start') as start:
            os.environ.pop(reportlaunch.SWITCH, None)
            first, second, third = self.command('--flow', A, '--group').split('\n\n---\n\n')
            self.assertEqual(json.loads(self.command('--flow', A))['explanation'],
                             {'text': 'The text of A.\n', 'commit': 'a' * 40, 'corrections': []})
        start.assert_not_called()
        for report, name in ((first, 'A'), (second, 'B')):
            commit = name.lower() * 10
            self.assertIn(f'**Explanation:** a model wrote this text. It describes the commit {commit}.'
                          f'\n\nThe text of {name}.\n\n**Checks:**\n', report)
            self.assertIn('| report-explanation | Flow | opus | host default | agrouter |', report)
            self.assertEqual(report.count('The text of '), 1)
        self.assertNotIn('Explanation', third)
        self.assertIn('None. No decision model started.', third)


class Runs(GroupCase):
    """Which flow still runs."""

    def test_what_makes_a_flow_run(self):
        story, alive = {'1': {'state': 'running'}}, {'pid': os.getpid()}
        question = {'qid': f'{B}.q1', 'flow': B, 'seq': 1, 'state': 'open'}
        self.add(A, 60, 1)
        for name, steps, last, session, record, runs in (
                ('a live session', {}, 50, dict(alive, status='running', ended=None), {}, True),
                ('a live conductor', {}, 50, {}, alive, True),
                ('an open question', {}, 50, {}, question, True),
                ('work left', story, 23, {}, {}, True),
                ('old work left', story, 25, {}, {}, False),
                ('no work left', {'1': {'state': 'failed'}}, 2, {}, {}, False)):
            with self.subTest(name):
                shutil.rmtree(self.folder(B), ignore_errors=True)
                self.add(B, 55, state='active', kind='complex', steps=steps)
                self.session(B, 54, last, **session)
                common.write_json(self.folder(B) / (
                    'questions/q1.json' if record is question else conductrec.RECORD), record)
                self.assertEqual(self.running(A), [B] if runs else [])
                self.assertEqual(self.group(A), [A, B])
                self.assertEqual(self.whole(A), not runs)

    def test_a_flow_that_runs_is_named_in_one_line(self):
        self.add(A, 5, 1)
        self.add(B, 4, state='active', design={'title': 'Users | and `mail`'})
        self.session(B, 4, 1, status='running', pid=os.getpid(), ended=None)
        self.add(C, 3, 2)
        line = f'**Still running:** {B} (Users \\| and \\`mail\\`)'
        text = self.command('--flow', A, '--text')
        self.assertEqual(text.split('\n\n')[2], line)
        self.assertTrue(text.split('\n\n')[1].startswith('**Result:** done'))
        self.assertEqual(text, reportgroup.text(A))
        text = self.command('--flow', A, '--group')
        self.assertEqual((text.count(HEAD), text.count(line)), (2, 1))
        self.assertTrue(text.endswith(f'\n\n---\n\n{line}\n'))
        self.assertTrue(self.whole(B))  # none of the other ones runs
        self.assertNotIn('Still running', self.command('--flow', B, '--text'))

    def test_two_flows_that_end_before_their_conductors_exit_both_get_their_report(self):
        for flow in (A, B):
            self.add(flow, 3, 0)
            self.session(flow, 2, 0, status='running', pid=os.getpid(), ended=None)
            common.write_json(self.folder(flow) / conductrec.RECORD,
                              {'state': 'running', 'pid': os.getpid()})
        for flow in (A, B):
            self.assertTrue(self.whole(flow))
            text = reportgroup.text(flow)
            self.assertEqual(text.count(HEAD), 2)
            self.assertNotIn('Still running', text)

    def test_an_epic_that_an_older_conductor_left_active_does_not_run(self):
        self.add(A, 5, state='active', kind='complex', steps={
            '1': {'state': 'done'}, '2': {'state': 'queued'}})
        self.session(A, 4, 2)
        common.write_json(self.folder(A) / conductrec.RECORD, {'state': 'done'})
        self.add(B, 3, 1)
        self.assertEqual(self.running(B), [])
        self.assertEqual(self.titles('--flow', A, '--group'), ['task 0', 'task 1'])


class Records(GroupCase):
    """Lost and damaged records, and what the command does to the other flows."""

    def test_a_flow_with_missing_records_gives_one_line_and_the_other_reports_go_on(self):
        self.add(A, 5, 1)
        self.session(B, 4, 2)
        self.folder(B).mkdir(parents=True)
        (self.folder(B) / 'flow.json').write_text('[]', encoding='utf-8')  # its session places it
        self.add(C, 3, 2, steps='damaged')
        text = self.command('--flow', A, '--group')
        self.assertEqual(text.count(HEAD), 1)
        self.assertEqual(text.split('\n\n---\n\n')[1:], [
            f'The records of the flow {flow} cannot make a report ({why}). To look at it, run '
            f'autopilot report --flow {flow}' + end for flow, why, end in (
                (B, 'no readable flow.json', ''), (C, 'AttributeError', '\n'))])
        for flow in (B, C):  # the user names it
            self.assertTrue(self.command('--flow', flow, '--text').startswith(
                f'The records of the flow {flow} cannot'))

    def test_a_group_report_starts_nothing_for_another_flow(self):
        self.add(A, 60, 1)
        self.add(B, 50, state='active', kind='complex', steps={'1': {'state': 'running'}})
        self.session(B, 49, 40)
        common.write_json(self.folder(B) / conductrec.RECORD, {'refused': 'its conductor stopped'})

        def files():
            return {p: p.read_bytes() for p in self.state.rglob('*') if p.is_file()}
        before = files()
        with mock.patch.object(conductlaunch, 'start', return_value={'method': 'fake'}) as start:
            self.assertEqual(self.titles('--flow', A, '--group'), ['task 0', 'task 1'])
            start.assert_not_called()
            self.assertEqual({argv[0] for argv in self.calls}, {'git'})
            self.assertFalse({argv[1] for argv in self.calls} & {'fetch', 'push', 'ls-remote'})
            self.assertEqual(files(), before)
            self.command('--flow', B, '--text')  # the flow that the user names gets its end pass
            start.assert_called_once_with(B, conductlaunch.END)

    def test_the_lost_records_come_back_before_the_group_is_made(self):
        with mock.patch.dict(os.environ, {mirror.FENCE: str(self.tmp)}), \
                mock.patch.dict(mirror._mirrors, clear=True), \
                mock.patch.object(common, 'git_common_dir', lambda cwd=None: self.git_dir):
            self.add(A, 5, 1)
            self.add(B, 4, state='active')
            folder = self.session(B, 4, 2)
            self.add(C, 3, 2)
            common.log_decision(self.folder(C), kind='note', by='user', text='the rule')
            whole = self.command('--flow', A, '--group')
            self.assertEqual(whole.count(HEAD), 3)
            for lost in (folder, folder / 'state.json', self.folder(C)):
                with self.subTest(lost.name):
                    shutil.rmtree(lost) if lost.is_dir() else lost.unlink()
                    mirror._mirrors.clear()  # as a new process
                    self.assertEqual(self.titles('--flow', A, '--group'),
                                     ['task 0', 'task 1', 'task 2'])
                    self.assertTrue(lost.exists())


class Command(GroupCase):
    def error(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as end:
            args = PARSER.parse_args(['report', *argv])
            args.fn(args)
        self.assertEqual(end.exception.code, 1)
        return json.loads(out.getvalue())['error']

    def test_the_command_line_prints_json_with_no_option_and_text_with_one(self):
        self.add(A, 2, 1)
        for option, start in (([], '{"flow": '), (['--text'], HEAD), (['--group'], HEAD)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.main(['report', '--flow', A, *option])
            self.assertTrue(out.getvalue().startswith(start), out.getvalue())

    def test_the_text_needs_a_known_flow(self):
        self.assertIn(f'unknown flow {A}', self.error('--flow', A, '--text'))
        self.assertFalse(self.folder(A).exists())
        for argv in (['--text'], ['--group'], ['s-1', '--text'], ['s-1', '--flow', A, '--group']):
            with self.subTest(argv):
                self.assertIn('need --flow ID and no session', self.error(*argv))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.command('--flow', A, '--text', '--group')

    def test_an_epic_that_ended_names_its_unfinished_stories(self):
        self.add(A, 5, 1, kind='complex', result='incomplete', steps={
            '1': {'state': 'done'}, '2': {'state': 'failed'}, '3': {'state': 'blocked'}})
        text = self.command('--flow', A, '--text')
        self.assertTrue(text.endswith(
            '\n\nThe epic ended, but these stories are not done: 2 (failed), 3 (blocked). Correct '
            f'the cause, then queue a story again: `autopilot design step <id> --flow {A} --state '
            'queued`\n'))
        self.assertNotIn('AP ', text)
        self.add(A, 5, 1, state='stopped', kind='complex', steps={'2': {'state': 'failed'}})
        self.assertNotIn('The epic ended', self.command('--flow', A, '--text'))
        self.assertEqual(flowgroup.unfinished(A), {})
        self.assertIsNone(flows.load_flow(A).get('reported'))


if __name__ == '__main__':
    unittest.main()

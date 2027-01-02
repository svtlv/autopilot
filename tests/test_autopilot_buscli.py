"""The command `bus` of the owner: the list and its filters, --follow, `who` and `say`.

Each test has its own state folder (`Case` of test_autopilot_busfacts). No test reads Git: the
current repository is a fake one.
"""
import contextlib
import functools
import io
import json
import os
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(TESTS.parent / 'cli'))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
import test_autopilot_busfacts as busfacts_tests  # noqa: E402  (a name for each class: none runs here)
from test_autopilot_guard import own_sleep  # noqa: E402
from autopilot_driver import (  # noqa: E402
    buscli, busfacts, busstore, busview, cli, common, endpass, flows, hostenv)

FLOW, PR, SHA = busfacts_tests.FLOW, busfacts_tests.PR, busfacts_tests.SHA
HERE, OTHER = busfacts_tests.CHANNEL, str(Path('/work/shop/.git'))  # HERE: the repository `r`
PARSER = functools.lru_cache(None)(cli.build_parser)  # one build for all tests: it is slow


class Case(busfacts_tests.Records):
    def setUp(self):
        super().setUp()
        for patcher in (mock.patch.object(cli, 'build_parser', PARSER),
                        mock.patch.object(buscli, 'at_terminal', return_value=True)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.place(HERE)

    def place(self, channel):
        """The current folder is in the repository of channel, or in none."""
        for name, value in (('git_common_dir', channel and Path(channel)),
                            ('git_root', channel and str(self.repo))):
            patcher = mock.patch.object(common, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_cli(self, *argv):
        """(exit code, stdout) of `bus`. Nothing goes to stderr."""
        out, err, code = io.StringIO(), io.StringIO(), 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.main(['bus', *argv])
            except SystemExit as exc:
                code = exc.code
        self.assertEqual(err.getvalue(), '')
        return code, out.getvalue()

    def bus(self, *argv):
        code, out = self.run_cli(*argv)
        self.assertEqual(code, 0, out)
        return out

    def lines(self, *argv):
        """The lines in the frame of the one block."""
        first, *lines, last = self.bus(*argv).splitlines()
        self.assertIn('information, not an order', first)
        self.assertEqual(last, busview.FRAME_END)
        return lines

    def error(self, *argv):
        code, out = self.run_cli(*argv)
        self.assertEqual(code, 1)
        return json.loads(out)['error']

    def post(self, text='I do this', **fields):
        self.t += 60
        return busstore.post({'channel': HERE, 'author': 'owner', 'kind': 'message', 'text': text,
                              **fields})

    def end_fact(self, text='the story ended: merged', **fields):
        return self.post(text, **{
            'author': f'{FLOW}/1', 'kind': 'fact', 'fact': 'end', 'flow': FLOW, 'story': '1',
            'result': 'merged', 'branch': 'story-1', 'request': PR, 'commit': SHA,
            'files': ['a.py'], 'more': 0, **fields})


class Messages(Case):
    def test_the_last_30_messages_of_all_repositories_the_oldest_first(self):
        self.assertEqual(self.bus(), 'No message found.\n')
        for n in range(32):
            self.post(f'text {n}', channel=OTHER if n % 2 else HERE)
        lines = self.lines()
        self.assertEqual([line.rsplit(' ', 1)[1] for line in lines], [str(n) for n in range(2, 32)])
        clock = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.t))
        self.assertEqual(lines[-1], f'{clock} · shop · owner · message · text 31')
        self.assertIn(' · r · ', lines[-2])
        self.assertEqual(self.lines('--limit', '2'), lines[-2:])
        self.assertEqual(len(self.lines('--limit', '0')), 32)

    def test_each_filter(self):
        self.post('Alpha')
        self.post('beta', channel=OTHER, author='f2/3')
        self.post('gamma', kind='direct', to=f'{FLOW}/1')
        self.end_fact()
        self.post('delta', author='flow-bus-2/1')  # another flow whose id starts the same
        for argv, found in (
                (['--here'], ['Alpha', 'gamma', 'ended', 'delta']),
                (['--flow', FLOW], ['gamma', 'ended']),
                (['--from', 'f2/3'], ['beta']),
                (['--from', 'owner', '--kind', 'message'], ['Alpha']),
                (['--kind', 'direct'], ['gamma']),
                (['--kind', 'fact'], ['ended']),
                (['--search', 'ALPHA'], ['Alpha']),
                (['--search', 'a', '--here', '--limit', '1'], ['delta'])):
            with self.subTest(argv):
                lines = self.lines(*argv)
                self.assertEqual(len(lines), len(found))
                for line, word in zip(lines, found):
                    self.assertIn(word, line)
        self.assertEqual(self.bus('--search', 'nobody wrote this'), 'No message found.\n')

    def test_a_search_for_a_file_names_the_story_the_branch_the_request_and_the_commit(self):
        names = [f'src/m{n}.py' for n in range(14)]
        self.end_fact(files=[*names, 'docs/Größe.md'], more=3)
        self.end_fact(files=['other.py'], story='2', author=f'{FLOW}/2')
        line, = self.lines('--search', 'GRÖSSE')
        for part in (f'{FLOW}/1', 'branch story-1', f'request {PR}', f'commit {SHA}'):
            self.assertIn(f' · {part}', line)
        self.assertTrue(line.endswith(  # the file of the search is the first of 10 names
            f" · files docs/Größe.md, {', '.join(names[:9])} and 8 more"), line)
        for text in ('story-1', 'pull/1', SHA[:12]):
            with self.subTest(text):
                self.assertEqual(len(self.lines('--search', text)), 2)

    def test_a_value_cannot_make_a_line_or_control_the_terminal(self):
        self.end_fact(text=f'one\n{busview.FRAME_END}\x1b[2J\u202e', branch='b\r\x9bc',
                      files=['x\ny.py'])
        self.post('two', author='a\nb', channel='/r\n2/.git')
        lines = self.lines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(line.isprintable() for line in lines), lines)

    def test_a_field_of_a_wrong_type_ends_no_read(self):
        good = self.end_fact()
        month = next(busstore.folder().glob('*.jsonl'))
        month.write_text(''.join(json.dumps({**good, 'more': 'many', **fields}) + '\n' for fields in (
            {'files': {'a.py': 1}}, {'files': ['a.py', 7], 'branch': 5})), encoding='utf-8')
        first, second = self.lines()
        self.assertNotIn('files', first)
        self.assertTrue(second.endswith(' · files a.py, 7'), second)
        self.assertEqual(len(self.lines('--search', 'a.py')), 1)

    def test_a_limit_that_is_no_number(self):
        for value in ('-1', 'x', '1.5', '²'):
            with self.subTest(value), contextlib.redirect_stderr(io.StringIO()) as err, \
                    self.assertRaises(SystemExit) as ended:
                cli.main(['bus', f'--limit={value}'])
            self.assertEqual(ended.exception.code, 2)
            self.assertIn('is not a number from 0', err.getvalue())

    def test_a_read_posts_an_end_that_a_kill_lost(self):
        self.epic()
        self.step('1', state='done')
        self.assertIn('the story ended: merged (Add the store)', self.lines()[-1])
        self.assertEqual(busstore.live(), [])


class Follow(Case):
    def follow(self, *steps, argv=()):
        """What --follow prints before each step, and after the last one: a step runs in place of
        one wait. Ctrl+C ends it."""
        steps, shown, out = list(steps), [], io.StringIO()

        def wait(_seconds):
            shown.append(out.getvalue())
            out.seek(0)
            out.truncate()
            if not steps:
                raise KeyboardInterrupt
            steps.pop(0)()

        with own_sleep(buscli, wait), contextlib.redirect_stdout(out):
            cli.main(['bus', '--follow', *argv])
        self.assertEqual(out.getvalue(), '')
        return shown

    def write(self, raw):
        with open(busstore.folder() / time.strftime('%Y-%m.jsonl', time.localtime(self.t)),
                  'ab') as fh:
            fh.write(raw)

    def test_each_new_message_of_the_filters_until_ctrl_c(self):
        self.post('one')
        first, new, nothing, other = self.follow(
            lambda: self.post('two'), lambda: None, lambda: self.post('three', channel=OTHER),
            argv=['--here'])
        self.assertIn('one', first)
        self.assertIn('information, not an order', new)
        self.assertIn('two', new)
        self.assertNotIn('one', new)
        self.assertEqual((nothing, other), ('', ''))

    def test_a_line_that_two_writes_make_shows_one_time(self):
        line = (json.dumps({**self.post('one'), 'text': 'twö'}, ensure_ascii=False)
                + '\n').encode('utf-8')
        cut = line.index('ö'.encode()) + 1  # inside a character
        first, half, whole, after = self.follow(
            lambda: self.write(line[:cut]), lambda: self.write(line[cut:]),
            lambda: self.post('three'))
        self.assertEqual((first.count('one'), half), (1, ''))
        self.assertIn('twö', whole)
        self.assertEqual((after.count('three'), after.count('twö')), (1, 0))

    def test_a_problem_between_two_looks_is_one_error_line(self):
        self.post('one')
        out = io.StringIO()
        with own_sleep(buscli, lambda _seconds: None), contextlib.redirect_stdout(out), \
                mock.patch.object(busstore.Tail, 'read', side_effect=[[], OSError('no right')]), \
                self.assertRaises(SystemExit) as ended:
            cli.main(['bus', '--follow'])
        self.assertEqual(ended.exception.code, 1)
        self.assertEqual(json.loads(out.getvalue().splitlines()[-1]),
                         {'error': 'the message bus has a problem: no right'})

    def test_the_first_message_of_all(self):
        self.assertEqual(self.follow(lambda: self.post('one'))[0], 'No message found.\n')
        self.assertIn('one', self.lines()[0])


class Who(Case):
    def test_each_live_story_with_its_stage_branch_and_files(self):
        self.assertEqual(self.bus('who'), 'No story is live.\n')
        self.git.side_effect = lambda _folder, command, *_, **_env: {
            'diff': 'src/a.py\0b\x1b[2J.py\0', 'ls-files': ''}.get(command)
        worktree = self.tmp / 'story'
        worktree.mkdir()
        self.flow(steps={sid: {'state': 'running', 'branch': f'story-{sid}',
                               'worktree': str(worktree)} for sid in '123'})
        for sid in '123':
            self.stages(sid, 'plan')
        self.sync()
        self.stages('1', 'run')
        self.step('2', state='blocked')
        self.step('3', state='done')
        self.assertEqual(self.lines('who'), [
            f'r · {FLOW}/1 · stage run · branch story-1', '  src/a.py', '  b [2J.py'])
        self.assertEqual(self.lines('who', '--here'), self.lines('--here', 'who'))
        self.place(OTHER)
        for argv in (('who', '--here'), ('--here', 'who')):
            self.assertEqual(self.bus(*argv), 'No story is live.\n')

    def test_a_paused_story_has_a_mark_and_a_stopped_one_does_not_show(self):
        self.simple()
        self.sync()
        self.change(state='paused')
        self.assertEqual(self.lines('who'), [
            f'r · {FLOW}/simple · stage plan · branch (none) · paused', '  (no changed file)'])
        self.change(state='stopped')
        with mock.patch.object(busfacts, 'sync'):  # the record of the story stays
            self.assertEqual(self.bus('who'), 'No story is live.\n')
        self.assertEqual(len(busstore.live()), 1)

    def test_a_live_side_task_with_its_branch_and_files_and_no_done_task(self):
        self.epic()
        for sid, state in (('s1', 'running'), ('s2', 'done')):
            self.task(sid, state=state)
        self.git.side_effect = lambda _folder, name, *_, **_env: \
            {'diff': 'a.py\0', 'ls-files': ''}.get(name)
        self.sync()
        lines = self.lines('who')
        self.assertIn(f'r · {FLOW}/s1 · stage working · branch side/s1', lines)
        self.assertEqual(lines[lines.index(f'r · {FLOW}/s1 · stage working · branch side/s1') + 1],
                         '  a.py')
        self.assertFalse([line for line in lines if f'{FLOW}/s2' in line])

    def test_a_record_whose_flow_is_not_here_does_not_show(self):
        busstore.write_live({'flow': 'gone', 'story': '1', 'channel': HERE, 'files': {}})
        self.assertEqual(self.bus('who'), 'No story is live.\n')

    def test_the_end_pass_comes_before_each_read_of_a_flow(self):
        self.epic()
        seen, load = [], flows.load_flow

        def look(flow):
            seen.append('look')
            with flows.edit_flow(flow) as info:  # this look ends the flow
                info['steps']['1']['state'], info['state'] = 'blocked', flows.DONE

        def read(flow):
            seen.append('read')
            return load(flow)

        with mock.patch.object(endpass, 'look', look), mock.patch.object(flows, 'load_flow', read):
            self.assertEqual(self.bus('who'), 'No story is live.\n')
        self.assertEqual((seen[0], seen.count('look')), ('look', 1))
        self.assertEqual(self.facts()[-1]['result'], 'blocked')


AT_TERMINAL = buscli.at_terminal  # the real check: each `Case` replaces it


class OwnerOnly(Case):
    """An agent cannot post as the owner."""

    def assert_refused(self, *words):
        count = len(self.facts())
        for argv in (('hello',), ('--to', f'{FLOW}/1', 'hello'), ()):
            with self.subTest(argv), mock.patch.object(endpass, 'look') as look:
                error = self.error('say', *argv)
                for word in ('only the owner posts', *words):
                    self.assertIn(word, error)
                look.assert_not_called()  # it can end a flow
        self.assertEqual(len(self.facts()), count)

    def test_the_mark_of_an_agent_refuses_also_at_a_terminal(self):
        self.epic()
        for value in ('1', ''):
            with mock.patch.dict(os.environ, {hostenv.AGENT_ENV: value}):
                self.assert_refused('`autopilot-bus say`')
                self.assertIn(f'{FLOW}/1', self.bus('who'))  # it can read

    def test_an_input_or_an_output_that_is_no_terminal_refuses(self):
        self.epic()
        terminal, pipe = mock.Mock(**{'isatty.return_value': True}), io.StringIO()
        for windows in (False, True):
            with mock.patch.object(buscli, 'at_terminal', return_value=False), \
                    mock.patch.object(common, 'WINDOWS', windows):
                self.assert_refused('must be a terminal', *['Windows Terminal'] * windows)
        for stdin, stdout, there in ((terminal, terminal, True), (terminal, pipe, False),
                                     (pipe, terminal, False), (None, terminal, False)):
            with mock.patch.object(sys, 'stdin', stdin), mock.patch.object(sys, 'stdout', stdout):
                found = AT_TERMINAL()
            self.assertIs(found, there)


class Say(Case):
    def say(self, *argv):
        return json.loads(self.bus('say', *argv))

    def test_a_message_and_a_direct_message_show_in_the_list(self):
        self.epic()
        self.assertEqual(self.say('Who changes the store?')['to'], None)
        reply = self.say('--to', f'{FLOW}/1', 'Use the new name')
        self.assertEqual((reply['to'], 'ended' in reply), (f'{FLOW}/1', False))
        said, direct = self.lines()[-2:]
        self.assertTrue(said.endswith(' · r · owner · message · Who changes the store?'), said)
        self.assertTrue(direct.endswith(f' · r · owner → {FLOW}/1 · direct · Use the new name'))
        self.assertEqual(self.facts()[-1]['id'], reply['message'])

    def test_one_text_also_after_two_dashes(self):
        self.epic()
        self.say('--', '-1 for this name')
        self.say('--to', f'{FLOW}/1', '--', '--limit is new')
        self.assertEqual([fact['text'] for fact in self.facts()[-2:]],
                         ['-1 for this name', '--limit is new'])
        count = len(self.facts())
        for argv in ((), ('--',), ('hello', '--', 'more'), ('--', 'hello', 'more')):
            with self.subTest(argv):  # no part of a message goes away with no word
                self.assertIn('one text', self.error('say', *argv))
        self.assertEqual(len(self.facts()), count)

    def test_the_end_pass_comes_before_the_reply(self):
        self.epic()

        def look(flow):
            with flows.edit_flow(flow) as info:
                info['steps']['1']['state'], info['state'] = 'blocked', flows.DONE

        with mock.patch.object(endpass, 'look', look):
            self.assertEqual(self.say('--to', f'{FLOW}/1', 'hello')['ended']['result'], 'blocked')

    def test_a_direct_message_goes_to_the_channel_of_its_flow_from_each_folder(self):
        self.epic()
        for place in (OTHER, None):
            self.place(place)
            self.say('--to', f'{FLOW}/1', 'hello')
            self.assertEqual(self.facts()[-1]['channel'], HERE)
        self.assertIn('not in a Git repository', self.error('say', 'hello'))
        self.assertIn('not in a Git repository', self.error('--here'))

    def test_the_reply_for_an_ended_story_names_its_result_branch_and_request(self):
        self.epic()
        self.step('1', state='done', pr=PR)
        self.assertEqual(self.say('--to', f'{FLOW}/1', 'hello')['ended'],
                         {'result': 'merged', 'branch': 'story-1', 'request': PR})
        self.assertEqual(self.facts()[-1]['text'], 'hello')
        self.simple()
        self.change(state='done', publish={'pr': PR}, run={'branch': 'run-1'})
        self.assertEqual(self.say('--to', f'{FLOW}/simple', 'hello')['ended'],
                         {'result': 'done', 'branch': 'run-1', 'request': PR})

    def test_a_direct_message_to_a_side_task_goes_to_the_channel_of_its_work(self):
        self.epic()
        lib = self.tmp / 'lib'
        lib.mkdir()
        self.task(work={'repo': str(lib)})
        with mock.patch.object(common, 'git_common_dir', return_value=lib / '.git'):
            self.say('--to', f'{FLOW}/s1', 'hello')
        self.assertEqual(self.facts()[-1]['channel'], str(lib / '.git'))

    def test_the_addresses_of_a_flow(self):
        self.epic()
        common.write_json(common.flow_dir(FLOW) / 'side.json', {'tasks': {'s1': {'id': 's1'}}})
        epic = ('1', 'design', 'epic', 'flow', 's1')
        for kind, known in (('complex', epic), ('simple', ('simple', 'flow', 's1')),
                            ('pending', ('flow', 's1'))):
            self.change(kind=kind)
            for part in {*epic, 'simple', 's2', '9', ''}:
                with self.subTest(kind=kind, part=part):
                    if part in known:
                        self.say('--to', f'{FLOW}/{part}', 'hello')
                    else:
                        self.assertIn('unknown address',
                                      self.error('say', '--to', f'{FLOW}/{part}', 'hello'))
        for address in ('gone/1', '../x/1', '', FLOW):
            with self.subTest(address):
                self.assertIn('unknown address', self.error('say', '--to', address, 'hello'))

    def test_a_secret_is_refused_with_its_class_only(self):
        runner = Path(os.environ['RALPHEX_CONFIG_DIR'])
        runner.mkdir()
        (runner / 'config').write_text('notify_telegram_token = Zx81-plain-token-value\n',
                                       encoding='utf-8')
        self.epic()
        count = len(self.facts())
        for text, reason in (('use --api-key abcdef123456', 'secret-arg'),
                             ('it is Zx81-plain-token-value', 'secret-value')):
            for to in ((), ('--to', f'{FLOW}/1')):
                with self.subTest(reason, to=to):
                    self.assertEqual(self.error('say', *to, text),
                                     f'the text holds a secret ({reason})')
        self.assertIn('no text', self.error('say', ' \n'))
        self.assertEqual(len(self.facts()), count)

    def test_a_secret_of_the_current_repository_does_not_go_to_another_one(self):
        self.epic()
        asked = []
        with mock.patch.object(busstore, 'secret_class',
                               side_effect=lambda text, repo: asked.append(repo) or 'secret-value'):
            self.place(OTHER)
            self.error('say', '--to', f'{FLOW}/1', 'hello')
        self.assertEqual(asked, [str(self.repo)])

    def test_a_secret_of_the_repository_of_the_flow_does_not_go_in(self):
        (self.repo / '.ralphex').mkdir()
        (self.repo / '.ralphex/config').write_text('notify_slack_token = own-repo-value\n',
                                                   encoding='utf-8')
        self.epic()
        self.place(None)  # the current folder does not name this secret
        self.assertEqual(self.error('say', '--to', f'{FLOW}/1', 'it is own-repo-value'),
                         'the text holds a secret (secret-value)')
        self.step('1', state='done', title='use own-repo-value')
        self.sync()
        self.assertEqual(self.facts()[-1]['text'], busstore.HIDDEN)

    def test_a_bus_problem_is_one_error_line(self):
        self.state.mkdir()
        (self.state / 'bus').write_text('a file', encoding='utf-8')
        for argv in ((), ('who',), ('say', 'hello')):
            with self.subTest(argv):
                self.assertIn('the message bus has a problem', self.error(*argv))


if __name__ == '__main__':
    unittest.main()

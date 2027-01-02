"""One agent on the message bus (`busagent`): what it reads, searches and posts, its limits and its
read mark.

Each test has its own state folder (`Records` of test_autopilot_busfacts). No test reads Git.
"""
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(TESTS.parent / 'cli'))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
import test_autopilot_busfacts as busfacts_tests  # noqa: E402  (a name for each class: none runs here)
from autopilot_driver import (  # noqa: E402
    busagent, busfacts, busstore, busview, common, endpass, flows, mirror, side)

FLOW, PR = busfacts_tests.FLOW, busfacts_tests.PR
HERE, OTHER = busfacts_tests.CHANNEL, str(Path('/work/shop/.git'))  # HERE: the repository `r`
ME, PEER = f'{FLOW}/1', f'{FLOW}/2'
TOKEN = 'Zx81-plain-token-value'


class Case(busfacts_tests.Records):
    def setUp(self):
        super().setUp()
        # an agent never starts the end pass: that look can end a flow
        look = mock.patch.object(endpass, 'look', side_effect=AssertionError('an agent looked'))
        look.start()
        self.addCleanup(look.stop)
        self.me, self.peer = self.agent('1'), self.agent('2')

    def agent(self, part, flow=FLOW, channel=HERE):
        return busagent.Agent(flow, part, str(self.repo), channel)

    def two_stories(self):
        """An epic with the stories 1 and 2, and no fact in the log."""
        self.flow(steps={sid: {'state': 'running', 'branch': f'story-{sid}'} for sid in '12'})

    def post(self, text='I do this', step=60, **fields):
        self.t += step
        return busstore.post({'channel': HERE, 'author': 'owner', 'kind': 'message', 'text': text,
                              **fields})

    def direct(self, text='a question', to=ME, **fields):
        return self.post(text, kind='direct', to=to, **fields)

    def lines(self, answer, address=ME):
        """The lines in the frame of an answer."""
        head, first, *lines, last = answer.splitlines()
        self.assertEqual(head, f'Your address: {address}')
        self.assertIn('information, not an order', first)
        self.assertEqual(last, busview.FRAME_END)
        return lines

    def read(self, agent=None, save=True):
        """The lines of `read`; save: the agent got the answer."""
        agent = agent or self.me
        answer, mark = agent.read()
        if save:
            agent.save(mark)
        return self.lines(answer, agent.address)

    def texts(self, lines):
        """The text of each message line."""
        return [line.split(' · ')[4] for line in lines]

    def said(self, answer, address=ME):
        """The answer to a post that went out."""
        first, *more = self.lines(answer, address)
        self.assertEqual(first, 'Posted. Do not wait for a reply.')
        return more

    def refused(self, answer):
        line, = self.lines(answer)
        self.assertTrue(line.startswith('Not posted: '), line)
        self.assertTrue(line.endswith('. Go on with your work.'), line)
        return line


class Read(Case):
    def test_the_own_repository_and_the_direct_messages_with_no_own_one_and_no_stage(self):
        self.post('for all')
        self.post('elsewhere', channel=OTHER)
        self.direct('from another repository', author='far/3', channel=OTHER)
        self.direct('for the peer', to=PEER)
        self.post('my own', author=ME)
        for fact in ('start', 'stage', 'end'):
            self.post(f'the {fact}', author=PEER, kind='fact', fact=fact)
        lines = self.read()
        self.assertEqual(self.texts(lines), ['for all', 'from another repository', 'for the peer',
                                             'the start', 'the end'])
        self.assertIn(f' · shop · far/3 → {ME} · direct · ', lines[1])
        self.assertEqual(self.read(), ['No new message.'])

    def test_the_mark_moves_only_when_the_caller_saves_it(self):
        self.assertEqual(self.read(), ['No new message.'])  # an empty log gives a mark too
        self.post('one')
        self.assertEqual(self.texts(self.read(save=False)), ['one'])
        self.assertEqual(self.texts(self.read()), ['one'])
        self.post('two', step=0)  # the same time as the mark
        self.assertEqual(self.texts(self.read()), ['two'])
        self.assertEqual(self.read(), ['No new message.'])

    def test_with_a_mark_the_direct_ones_then_the_oldest_and_the_other_ones_wait(self):
        self.read()
        for n in range(40):
            self.post(f'text {n}')
        self.direct('ask one')
        self.direct('ask two')
        *lines, last = self.read()
        self.assertEqual(self.texts(lines), [*(f'text {n}' for n in range(28)), 'ask one', 'ask two'])
        self.assertEqual(last, 'Not shown: 12 more new messages. Read again to see the rest.')
        self.post('text 40')
        self.assertEqual(self.texts(self.read()), [f'text {n}' for n in range(28, 41)])
        self.assertEqual(self.read(), ['No new message.'])

    def test_with_no_mark_the_direct_ones_then_the_newest_and_the_other_ones_count_as_read(self):
        self.direct('ask one')
        for n in range(30):
            self.post(f'text {n}')
        *lines, last = self.read()
        self.assertEqual(self.texts(lines), ['ask one', *(f'text {n}' for n in range(1, 30))])
        self.assertEqual(last, 'Not shown: 1 older message. A search finds old messages.')
        self.assertEqual(self.read(), ['No new message.'])
        self.assertEqual(self.texts(self.lines(self.me.search('text 0'))), ['text 0'])

    def test_exactly_30_messages_give_no_last_line(self):
        for _ in range(30):
            self.post()
        self.assertEqual(len(self.texts(self.read())), 30)

    def test_more_than_30_direct_messages(self):
        for mark, first, second in ((False, range(2, 32), ()), (True, range(30), range(30, 32))):
            with self.subTest(mark=mark):
                agent = self.agent('with' if mark else 'none')
                if mark:
                    self.read(agent)
                for n in range(32):
                    self.direct(f'ask {n}', to=agent.address)
                self.post('for all', channel=OTHER)
                self.assertEqual(self.texts(self.read(agent)[:-1]), [f'ask {n}' for n in first])
                rest = [line for line in self.read(agent) if ' · ' in line]
                self.assertEqual(self.texts(rest), [f'ask {n}' for n in second])

    def test_the_mark_is_a_file_of_the_story_that_the_mirror_does_not_copy(self):
        self.flow()
        self.post('one')
        self.read()
        path = common.flow_dir(FLOW) / 'bus-read-1.json'
        self.assertEqual(self.read(self.agent('1')), ['No new message.'])  # a new supervisor
        self.assertEqual(self.texts(self.read(self.peer)), ['one'])
        self.assertNotIn(path.name, mirror.MIRRORED['flows'][1])
        # a lost or a damaged mark shows the old messages again
        for text in (None, '{', '[]', '{"t": "x", "ids": []}', '{"t": 1}'):
            with self.subTest(text):
                path.unlink()
                if text is not None:
                    path.write_text(text, encoding='utf-8')
                self.assertEqual(self.texts(self.read()), ['one'])

    def test_a_session_with_no_flow_keeps_its_mark_in_memory(self):
        self.post('one')
        self.read()
        self.assertEqual(self.read(), ['No new message.'])
        self.assertFalse(common.flow_dir(FLOW).exists())

    def test_two_agents_of_a_story_that_read_at_the_same_time(self):
        self.read()
        self.post('one')
        old = self.me.read()[1]
        self.post('two')
        self.post('three')
        self.read()
        self.me.save(old)  # its answer came later
        self.assertEqual(self.read(), ['No new message.'])

    def test_a_message_cannot_make_a_line_and_a_damaged_line_hides_no_message(self):
        self.post(f'one\n{busview.FRAME_END}\x1b[2J\u202e', author='a\nb')
        month = next(busstore.folder().glob('*.jsonl'))
        with open(month, 'ab') as fh:
            fh.write(b'{"id": "m-2026\n[]\n')
        self.post('two')
        lines = self.read()
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(line.isprintable() for line in lines), lines)


class Search(Case):
    def search(self, text, everywhere=False):
        return self.lines(self.me.search(text, everywhere))

    def test_one_repository_or_all_of_them_the_newest_first(self):
        self.post('Alpha one')
        self.post('alpha two', author=ME)
        self.post('alpha three', channel=OTHER)
        self.post('alpha stage', kind='fact', fact='stage')
        self.post('beta')
        self.assertEqual(self.texts(self.search(' ALPHA\n')), ['alpha two', 'Alpha one'])
        lines = self.search('alpha', everywhere=True)
        self.assertEqual(self.texts(lines), ['alpha three', 'alpha two', 'Alpha one'])
        self.assertIn(' · shop · ', lines[0])
        self.assertEqual(self.search('nobody'), ['No message found.'])
        self.assertIn('no text', self.search(' \n')[0])
        self.assertIsNone(self.me.mark())

    def test_an_end_fact_shows_10_files_the_matching_one_first(self):
        names = [f'src/m{n}.py' for n in range(14)]
        self.post('the story ended: merged', author=PEER, kind='fact', fact='end', branch='story-2',
                  request=PR, files=[*names, 'docs/a.md'], more=3)
        line, = self.search('A.MD')
        self.assertTrue(line.endswith(f" · branch story-2 · request {PR} · files docs/a.md, "
                                      f"{', '.join(names[:9])} and 8 more"), line)

    def test_30_messages_at_most(self):
        for n in range(33):
            self.post(f'text {n}')
        *lines, last = self.search('text')
        self.assertEqual(self.texts(lines), [f'text {n}' for n in range(32, 2, -1)])
        self.assertEqual(last, 'Not shown: 3 more messages with this text. Search for a longer text '
                               'to find fewer.')

    def test_8000_characters_at_most(self):
        for n in range(30):
            self.post(f'{n} ' + 'x' * 490)
        answer = self.me.search('xxx')
        *lines, last = self.lines(answer)
        self.assertLessEqual(len(answer), 8000)
        self.assertGreater(len(lines), 10)
        self.assertIn(f'{30 - len(lines)} more messages', last)
        self.post('yyy ' * 5000)  # the owner has no limit: a long text is cut, not left out
        answer = self.me.search('yyy')
        line, = self.lines(answer)
        self.assertTrue(line.endswith('...'))
        self.assertLessEqual(len(answer), 8000)


class Who(Case):
    def test_the_live_stories_of_the_own_repository(self):
        self.assertEqual(self.lines(self.me.who()), ['No story is live.'])
        self.two_stories()
        names = {f'm{n}.py': 1 for n in range(32)}
        for sid, channel, files in (('1', HERE, names), ('2', HERE, {}), ('3', OTHER, {})):
            with flows.edit_flow(FLOW) as info:
                info['steps'].setdefault(sid, {'state': 'running'})
            busstore.write_live({'flow': FLOW, 'story': sid, 'channel': channel,
                                 'branch': f'story-{sid}', 'files': files})
        busstore.write_live({'flow': 'gone', 'story': '1', 'channel': HERE, 'files': {}})
        lines = self.lines(self.me.who())
        self.assertEqual(lines[0], f'r · {ME} · stage running · branch story-1')
        self.assertEqual(lines[1:3] + lines[30:], [
            '  m0.py', '  m1.py', '  m29.py', '  and 2 more', '',
            f'r · {PEER} · stage running · branch story-2', '  (no changed file)'])
        # the flow record is the truth: nobody posted the end, and the live record is still there
        self.step('1', state='done')
        self.assertEqual(self.lines(self.me.who())[0],
                         f'r · {PEER} · stage running · branch story-2')
        self.assertEqual(self.facts(), [])  # `who` of an agent posts no fact


class Say(Case):
    def test_the_driver_sets_the_author_and_the_channel(self):
        self.two_stories()
        self.assertEqual(self.said(self.me.say(' I change the store\n')), [])
        far = self.agent('design', flow='far', channel=OTHER)
        self.assertEqual(self.said(far.say('Which name?', PEER), 'far/design'), [])
        self.assertEqual([[message[key] for key in ('channel', 'author', 'kind', 'to', 'text')]
                          for message in self.facts()], [
            [HERE, ME, 'message', None, 'I change the store'],
            [HERE, 'far/design', 'direct', PEER, 'Which name?']])
        self.assertEqual(self.texts(self.read(self.peer)), ['I change the store', 'Which name?'])
        self.assertEqual(self.texts(self.read(self.me)), ['Which name?'])

    def test_the_answer_for_an_ended_story_names_its_result_branch_and_request(self):
        self.two_stories()
        self.step('2', state='done', pr=PR)
        self.assertEqual(self.said(self.me.say('hello', PEER)), [
            f'The story {PEER} ended (result merged, branch story-2, request {PR}), so no agent of it '
            'reads the message.'])
        self.assertEqual(self.facts()[-1]['text'], 'hello')

    def test_the_answer_for_an_ended_story_shows_no_secret(self):
        runner = Path(os.environ['RALPHEX_CONFIG_DIR'])
        runner.mkdir()
        (runner / 'config').write_text(f'notify_telegram_token = {TOKEN}\n', encoding='utf-8')
        self.two_stories()
        self.step('2', state='done', branch=f'story-{TOKEN}', pr=PR)
        answer = self.me.say('hello', PEER)
        self.assertNotIn(TOKEN, answer)
        self.assertIn(f'branch {busstore.HIDDEN}, request {PR}', self.said(answer)[0])

    def test_a_run_with_no_flow_json_gets_a_direct_message(self):
        self.two_stories()
        hand = self.agent('flow', flow='flow-hand', channel=OTHER)
        meta = {'flow': hand.flow, 'repo': str(self.repo), 'kind': 'run'}
        common.write_json(common.state_root() / 'sessions' / 'run-1' / 'session.json', meta)
        with mock.patch.object(common, 'git_common_dir', return_value=Path(OTHER)):
            self.said(self.me.say('hello', hand.address))
            self.assertIn('the parts of the flow flow-hand are flow',
                          self.refused(self.me.say('hello', 'flow-hand/1')))
        self.assertEqual(self.facts()[-1]['channel'], OTHER)
        self.assertEqual(self.texts(self.read(hand)), ['hello'])

    def test_a_run_with_no_flow_json_hides_the_secrets_of_each_worktree(self):
        self.two_stories()
        hand = self.agent('flow', flow='flow-hand', channel=OTHER)
        other = self.repo.parent / 'worktree'
        (other / '.ralphex').mkdir(parents=True)
        (other / '.ralphex' / 'config').write_text(f'notify_telegram_token = {TOKEN}\n',
                                                   encoding='utf-8')
        for sid, repo in (('plan-1', self.repo), ('run-1', other)):
            meta = {'flow': hand.flow, 'repo': str(repo), 'kind': 'run'}
            common.write_json(common.state_root() / 'sessions' / sid / 'session.json', meta)
        with mock.patch.object(common, 'git_common_dir', return_value=Path(OTHER)):
            self.assertIn('secret-value', self.refused(self.me.say(f'use {TOKEN}', hand.address)))
        self.assertEqual(self.read(hand), ['No new message.'])

    def config(self, folder, token=TOKEN):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'config').write_text(f'notify_telegram_token = {token}\n', encoding='utf-8')

    def test_a_secret_of_a_story_worktree_stays_out_of_the_log(self):
        work = self.tmp / 'story-2'
        self.config(work / '.ralphex')
        self.two_stories()
        self.step('2', worktree=str(work))
        self.assertIn('secret-value', self.refused(self.me.say(f'it is {TOKEN}', PEER)))
        self.assertEqual(self.facts(), [])
        self.step('2', branch=f'story-{TOKEN}', pr=PR)
        self.stages('2', 'plan')
        self.sync()
        self.step('2', state='done')
        self.assertNotIn(TOKEN, self.me.say('hello', PEER))
        self.sync()
        self.assertNotIn(TOKEN, repr(self.facts()))
        self.assertIn(busstore.HIDDEN, repr(self.facts()))

    def test_a_secret_of_the_config_dir_of_a_session_is_refused(self):
        self.config(self.tmp / 'other')
        self.two_stories()
        meta = {'flow': FLOW, 'repo': str(self.repo), 'kind': 'run',
                'cli_args': ['--config-dir', str(self.tmp / 'other')]}
        common.write_json(common.state_root() / 'sessions' / 'run-1' / 'session.json', meta)
        for to in (None, PEER):
            with self.subTest(to):
                self.assertIn('secret-value', self.refused(self.me.say(f'it is {TOKEN}', to)))
        far = self.agent('design', flow='far', channel=OTHER)  # the files of the target count too
        line, = self.lines(far.say(f'it is {TOKEN}', PEER), far.address)
        self.assertIn('secret-value', line)
        self.assertEqual(self.facts(), [])

    def test_a_message_that_goes_to_nobody(self):
        self.two_stories()
        for to, reason in ((f'{FLOW}/9', 'the parts of the flow flow-bus are 1, 2, design, epic, flow'),
                           ('gone/1', 'no flow has the id'), ('../x\n/1', 'unknown address'),
                           ('', 'unknown address'), (ME, 'your own address'),
                           ('x' * 300 + '/1', 'unknown address'),
                           ('owner', 'post there')):
            with self.subTest(to):
                self.assertIn(reason, self.refused(self.me.say('hello', to)))
        self.assertIn('no text', self.refused(self.me.say(' \n')))
        self.assertEqual(self.facts(), [])

    def test_a_refused_secret_names_its_class_only(self):
        runner = Path(os.environ['RALPHEX_CONFIG_DIR'])
        runner.mkdir()
        (runner / 'config').write_text(f'notify_telegram_token = {TOKEN}\n', encoding='utf-8')
        self.two_stories()
        for to in (None, PEER):
            with self.subTest(to):
                line = self.refused(self.me.say(f'it is {TOKEN}', to))
                self.assertIn('the text holds a secret (secret-value)', line)
                self.assertNotIn(TOKEN, line)
        self.assertEqual(self.facts(), [])

    def test_a_secret_of_each_of_the_two_repositories(self):
        self.two_stories()
        own = self.tmp / 'own'
        for repo, token in ((self.repo, 'target-repo-value'), (own, 'own-repo-value')):
            (repo / '.ralphex').mkdir(parents=True)
            (repo / '.ralphex/config').write_text(f'notify_slack_token = {token}\n',
                                                  encoding='utf-8')
        agent = busagent.Agent(FLOW, '1', str(own), OTHER)
        for token in ('target-repo-value', 'own-repo-value'):
            with self.subTest(token):
                self.assertIn('secret-value', self.refused(agent.say(f'it is {token}', PEER)))
        self.assertEqual(self.facts(), [])


    def test_a_secret_of_the_folder_of_a_dir_task_is_refused(self):
        self.two_stories()
        top, around = self.tmp / 'lib', 'token-of-the-repository'
        work = top / 'sub'
        (top / '.git').mkdir(parents=True)
        self.config(work / '.ralphex')
        self.config(top / '.ralphex', around)
        self.task(work={'kind': 'dir', 'path': str(work), 'repo': None})
        agent = self.agent('s1')
        for token in (TOKEN, around):
            with self.subTest(token):
                line, = self.lines(agent.say(f'it is {token}'), agent.address)
                self.assertIn('secret-value', line)
        self.assertEqual(self.facts(), [])

    @unittest.skipIf(os.name == 'nt' or os.geteuid() == 0, 'no folder permissions to take away')
    def test_a_locked_folder_of_a_dir_task_does_not_stop_the_chat(self):
        self.two_stories()
        top = self.tmp / 'lib'
        work = top / 'locked' / 'sub'
        work.mkdir(parents=True)
        (top / '.git').mkdir()
        self.config(top / '.ralphex')
        self.task(state='done', work={'kind': 'dir', 'path': str(work), 'repo': None})
        (top / 'locked').chmod(0)
        self.addCleanup((top / 'locked').chmod, 0o755)
        self.said(self.me.say('hello', PEER))
        # the repository above the locked folder can still be read
        self.assertIn('secret-value', self.refused(self.me.say(f'it is {TOKEN}', PEER)))

    @unittest.skipIf(os.name == 'nt', 'a symbolic link needs a privilege on Windows')
    def test_a_link_loop_of_a_dir_task_does_not_stop_the_chat(self):
        self.two_stories()
        loop = self.tmp / 'loop'
        loop.symlink_to(loop)
        self.task(state='done', work={'kind': 'dir', 'path': str(loop), 'repo': None})
        self.said(self.me.say('hello', PEER))

    def test_a_task_that_goes_away_during_a_direct_message_is_refused(self):
        self.two_stories()
        self.task()
        ending = busfacts.ending

        def rolled_back(flow, part):  # the start of the task fails after the check of the address
            with side.edit(flow) as tasks:
                tasks.clear()
            return ending(flow, part)

        with mock.patch.object(busfacts, 'ending', rolled_back):
            self.assertIn('s1', self.refused(self.me.say('hello', f'{FLOW}/s1')))
        self.assertEqual(self.facts(), [])

    def test_the_address_check_reads_the_side_tasks_one_time(self):
        self.two_stories()
        self.task(state='starting')
        tasks_of, seen = side.tasks_of, []

        def removed_after_one_read(flow):  # the start fails between two reads
            seen.append(flow)
            return tasks_of(flow) if len(seen) == 1 else {}

        with mock.patch.object(side, 'tasks_of', removed_after_one_read):
            self.assertRaisesRegex(flows.FlowError, 'did not start', busview.target, f'{FLOW}/s1')

    def test_a_side_task_that_did_not_start_gets_no_direct_message(self):
        self.two_stories()
        for state in ('starting', 'stopped'):
            with self.subTest(state):
                self.task(state=state)
                self.assertIn('did not start', self.refused(self.me.say('hello', f'{FLOW}/s1')))
        self.assertEqual(self.facts(), [])
        self.task(state='stopped', ran=busfacts_tests.START_T)  # it ran: no other task gets the id
        self.said(self.me.say('hello', f'{FLOW}/s1'))

    def test_an_agent_with_no_channel_sees_its_direct_messages_only(self):
        self.post('a channel of nobody', channel='')
        self.direct('for the peer', to=PEER, channel='')
        self.direct('for me', channel='')
        lost = self.agent('1', channel='')
        line, = self.read(lost)
        self.assertTrue(line.endswith(' · for me'), line)
        self.assertIn('No message found.', lost.search('peer'))
        busstore.write_live({'flow': FLOW, 'story': '2', 'channel': '', 'files': {}}, None, ())
        self.assertIn('No story is live.', lost.who())
        self.assertIn('`read` shows this message to no agent', lost.say('is anybody there'))
        self.assertEqual(self.facts()[-1]['text'], 'is anybody there')  # the owner reads it
        self.assertIn('is anybody there', self.agent(PEER.rpartition('/')[2]).search('anybody', True))

    def test_a_direct_message_to_a_side_task_goes_to_the_channel_of_its_work(self):
        self.two_stories()
        lib = self.tmp / 'lib'
        lib.mkdir()
        self.task(work={'repo': str(lib)})
        with mock.patch.object(common, 'git_common_dir', return_value=lib / '.git'):
            self.said(self.me.say('hello', f'{FLOW}/s1'))
        self.assertEqual(self.facts()[-1]['channel'], str(lib / '.git'))
        self.assertEqual(self.read(self.peer), ['No new message.'])
        far = self.agent('s1', channel=str(lib / '.git'))
        self.assertIn('hello', far.search('hello'))


class Limits(Case):
    def setUp(self):
        super().setUp()
        self.two_stories()

    def test_500_characters(self):
        self.said(self.me.say('x' * 500))
        self.assertIn('501 characters, and the limit is 500', self.refused(self.me.say('x' * 501)))
        self.assertEqual(len(self.facts()), 1)

    def test_20_messages_in_an_hour_for_one_story_and_no_fact_counts(self):
        start = self.t
        for n in range(30):  # facts of the driver have the author of the story
            self.post(author=ME, kind='fact', fact='stage', step=0)
        for n in range(20):
            self.t = start + n
            self.said(self.agent('1').say('hello', PEER if n % 5 == 0 else None))  # a new supervisor
        for to in (None, PEER):
            self.assertIn('20 messages in the last hour', self.refused(self.me.say('hello', to)))
        self.said(self.peer.say('hello'), PEER)  # another story
        self.t = start + busagent.HOUR_S - 1
        self.refused(self.me.say('hello'))
        self.t += 1  # the first one is an hour old
        self.said(self.me.say('hello'))
        self.refused(self.me.say('hello'))

    def test_6_direct_messages_in_an_hour_between_two_stories(self):
        start = self.t
        for n in range(6):  # both directions count
            self.t = start + n
            agent, to = (self.peer, ME) if n % 2 else (self.me, PEER)
            self.said(agent.say('hello', to), agent.address)
        self.assertIn(f'6 direct messages went between {PEER} and your story',
                      self.refused(self.me.say('hello', PEER)))
        self.assertIn('Not posted', self.peer.say('hello', ME))
        self.said(self.me.say('hello', f'{FLOW}/design'))  # another pair
        self.said(self.me.say('hello'))
        self.t = start + busagent.HOUR_S
        self.said(self.me.say('hello', PEER))
        self.refused(self.me.say('hello', PEER))

    def test_the_limits_are_read_under_the_lock_of_the_log(self):
        held, check = [], busagent.Agent._check_limits

        def look(*args):
            held.extend(path.name for path in common.held_locks())
            check(*args)

        with mock.patch.object(busagent.Agent, '_check_limits', look):
            self.said(self.me.say('hello'))
        self.assertEqual(held, [busstore.LOCK])


class Address(Case):
    def test_the_part_of_each_session(self):
        epic, simple = {'kind': 'complex', 'steps': {'2a': {}}}, {'kind': 'simple'}
        for info, meta, part in (
                (epic, {'kind': 'run', 'step': '2a'}, '2a'), (epic, {'kind': 'plan', 'step': '2a'}, '2a'),
                (epic, {'kind': 'plan', 'mode': 'design'}, 'design'),
                (epic, {'kind': 'plan', 'mode': 'design-review'}, 'design'),
                (simple, {'kind': 'plan'}, 'simple'), (simple, {'kind': 'run'}, 'simple'),
                (epic, {'kind': 'run'}, 'flow'), (None, {'kind': 'run'}, 'flow'),
                (epic, {'kind': 'decide', 'story': 'epic'}, 'epic'),
                (epic, {'kind': 'decide', 'story': None, 'budget_story': '2a'}, '2a'),
                (simple, {'kind': 'decide', 'story': None, 'budget_story': 'simple'}, 'simple'),
                (epic, {'kind': 'decide', 'story': None, 'budget_story': None}, 'flow')):
            with self.subTest(info=info, meta=meta):
                self.assertEqual(busagent.part_of(info, meta), part)

    def test_the_agent_of_a_session(self):
        meta = {'flow': FLOW, 'repo': str(self.repo), 'kind': 'run', 'step': '1'}
        with mock.patch.object(common, 'git_common_dir', return_value=Path(OTHER)):
            agent = busagent.Agent.of_session(meta)  # no flow.json: the repository gives the channel
            self.assertEqual((agent.address, agent.repo, agent.channel), (ME, str(self.repo), OTHER))
            self.two_stories()
            self.assertEqual(busagent.Agent.of_session(meta).channel, HERE)
        with mock.patch.object(common, 'git_common_dir', return_value=None):
            meta['flow'] = 'gone'
            self.assertEqual(busagent.Agent.of_session(meta).channel, '')


class Problem(Case):
    def test_a_problem_of_the_bus_is_an_os_error_for_the_caller(self):
        self.state.mkdir()
        (self.state / 'bus').write_text('a file', encoding='utf-8')
        for call in (self.me.read, self.me.who, lambda: self.me.search('x'),
                     lambda: self.me.say('hello')):
            with self.assertRaises(OSError):
                call()


if __name__ == '__main__':
    unittest.main()

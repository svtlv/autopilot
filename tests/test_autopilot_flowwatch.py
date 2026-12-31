"""Autopilot 2: the flow watcher (flow next), worker leases, flow list and the wake paths."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import types
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / 'cli/autopilot.py'
sys.path.insert(0, str(DRIVER.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from autopilot_driver import (  # noqa: E402
    account, acctswitch, common, conductrec, flows, flowtext, flowwatch, hooks, questions,
    switchreport, updateblock, watch)
from autopilot_driver.timing import NOT_ASKED  # noqa: E402
from test_autopilot_flows import FlowRepo  # noqa: E402
from test_autopilot_questions import default_policy  # noqa: E402


TAB = {'kind': 'tmux', 'handle': '%1', 'bin': '/usr/bin/tmux', 'socket': None}


def dead_pid():
    """The pid of a process that has exited."""
    proc = subprocess.Popen([sys.executable, '-c', 'pass'])
    proc.wait()
    return proc.pid


class FlowState(FlowRepo):
    """A flow and fake runner sessions of it (no supervisor), in this process."""

    def make_session(self, flow, name, step=None, status='running', pid=None, events=(),
                     started=None, **meta):
        sdir = self.state / 'sessions' / name
        (sdir / 'inbox').mkdir(parents=True)
        common.write_json(sdir / 'session.json', {
            'kind': meta.pop('kind', 'run'), 'flow': flow, 'repo': str(self.repo),
            'target': 'docs/plans/x.md', 'owner': meta.pop('owner', None),
            'queue_prompts': True, **({'step': step} if step is not None else {}), **meta})
        events = list(events)
        common.write_json(sdir / 'state.json', {
            'status': status, 'pid': os.getpid() if pid is None else pid,
            'seq': events[-1]['seq'] if events else 0, 'events': events,
            'started': common.now() if started is None else started})
        return sdir

    def add_events(self, sdir, *events):
        st = common.read_json(sdir / 'state.json')
        st['events'] += list(events)
        st['seq'] = events[-1]['seq']
        common.write_json(sdir / 'state.json', st)


class Clocked(FlowState):
    """flow next with a clock the test moves: each poll of the watcher moves it by POLL_S."""

    def setUp(self):
        super().setUp()
        default_policy(self)
        self.clock = 1_000_000.0
        for mod in (questions, flowwatch, flows, watch):
            patcher = unittest.mock.patch.object(mod, 'now', lambda: self.clock)
            patcher.start()
            self.addCleanup(patcher.stop)
        for patcher in (
                unittest.mock.patch.object(flowwatch, 'time', types.SimpleNamespace(
                    sleep=self.tick)),
                unittest.mock.patch.object(common, 'now', lambda: self.clock)):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'chat-1'
        self.flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']

    def tick(self, seconds):
        self.clock += seconds

    def next(self, timeout=3, flow=None):
        return flowwatch.flow_next(flow or self.flow, timeout)

    def add(self, question='Which store?', **kw):
        kw.setdefault('options', ['SQLite', 'Files'])
        kw.setdefault('recommend', 1)
        return questions.add(self.flow, kw.pop('sender', 'plan-1'), question, 'fewer services',
                             kw.pop('decision', 'choice'), **kw)['qid']


class FlowText(unittest.TestCase):
    """The exact text of a `flow next` report, with every kind of line."""

    def test_a_question_says_if_no_reply_ends_it(self):
        def line(**fields):
            return flowtext.question_lines({
                'qid': 'q1', 'from': 'driver', 'kind': 'question', 'never_expires': True,
                'decision': 'recovery', 'text': 'x', **fields})[0]
        self.assertIn('no auto-answer: its reason says what no reply does', line())
        for held in ({'never': True}, {'decision': 'draft'}, {'recommended': 'yes'}):
            self.assertIn('no auto-answer: waits for the user', line(**held))

    def test_every_line_of_a_full_report(self):
        question = {
            'qid': 'flow-1.q5', 'from': 'plan-1', 'story': 'Story 2: Api', 'kind': 'question',
            'options': ['a', 'b'], 'never_expires': True, 'replay': True, 'reminder': True,
            'not_shown': True, 'shown': False, 'text': 'Which one?\n  1. a'}
        out = {
            'flow': 'flow-1', 'kind': 'complex', 'stage': 'steps', 'state': 'stopping',
            'epic': 'Digest', 'switches': [], 'question': question,
            'stories': {'done': 1, 'total': 3, 'active': {'2': 'running', '3': 'failed'}},
            'waiting_for_you': [{'worker': 'story-2', 'qid': 'flow-1.q1'}], 'open_questions': 3,
            'flow_state': {'from': 'active', 'to': 'stopping'},
            'updates': ['[Story 2: Api · run] task 1 done'],
            'steps_changed': [
                {'step': '3', 'from': 'running', 'to': 'failed', 'title': 'Web',
                 'reason': 'tests\n  fail'},
                {'step': '4', 'from': None, 'to': 'planning', 'title': None, 'reason': 'x'}],
            'closed': [
                {'qid': 'flow-1.q2', 'state': 'stale', 'question': 'Pick',
                 'stale_reason': 'the session ended'},
                {'qid': 'flow-1.q3', 'state': 'answered', 'question': 'Run it?',
                 'answer': {'reason': NOT_ASKED, 'summary': 'yes'}},
                {'qid': 'flow-1.q4', 'state': 'answered', 'question': 'Store?',
                 'answer': {'waited_min': 9.6, 'summary': 'SQLite'},
                 'accept_error': 'the file changed'}],
            'lost': [{'session': 's-lost', 'kind': 'run', 'step': '2', 'status': 'running',
                      'log': '/x/output.log'}],
            'lapsed': [{'worker': 'driver', 'stage': 'run', 'step': None, 'quiet_s': 240}],
            'steps': {'2': {'title': 'Api'}, '3': {'title': 'Web'}}}
        self.assertEqual(flowwatch.flow_text(out).splitlines(), [
            'flow flow-1 · complex · stage steps · epic Digest · stopping · stories 1/3 done '
            '(2 running, 3 failed) · waiting for you: flow-1.q1 (worker story-2) · 2 more open '
            'question(s)',
            'FLOW active → stopping',
            updateblock.FLOW_MARK,
            '```text',
            '[Story 2: Api · run] task 1 done',
            'Story 3: Web: running → failed (tests fail)',
            'Story 4: new → planning',
            '• flow-1.q2 is stale, nothing sent: the session ended',
            f'⏩ Run it? → yes ({NOT_ASKED})',
            '⏱ flow-1.q4 no reply in 10 min: took "SQLite"',
            '```',
            updateblock.CLOSE_MARK,
            '! flow-1.q4: the epic was not accepted: the file changed',
            'LOST session s-lost (Story 2: Api · run): running but its supervisor exited · log: '
            '/x/output.log · run AP flow recover --flow flow-1',
            'QUIET WORKER driver (run): no lease for 4 min · check it, then run AP flow '
            'recover --flow flow-1',
            'QUESTION flow-1.q5 (from plan-1, Story 2: Api, question) · REPLAY (shown to an '
            'earlier chat) · REPOST (no reply yet: show it again) · NOT SHOWN (reported before, '
            'never shown) · no auto-answer: waits for the user',
            'show: show it, then run AP question shown flow-1.q5 --nudge: it starts the timer '
            'and prints the final text to show',
            'notify: send a push notification (PushNotification, or the equal tool of your '
            'host); else run AP question shown flow-1.q5 --notify',
            'reply: AP question answer flow-1.q5 --reply "<the reply of the user>"',
            'answer: AP question answer flow-1.q5 --choice N | --text "..." --by user',
            'more time: AP question extend flow-1.q5 --by 30m | --never',
            'next: run AP flow next --flow flow-1 again',
            '----- text to show (a preview: the text of question shown has the final time) -----',
            'Which one?',
            '  1. a',
            '----- end of text -----'])


SWITCH = {'old': 'a@x.test', 'new': 'b@x.test', 'stage': 'run', 'story': '2', 'sessions': [
    {'session': 's-run', 'outcome': 'moved', 'text': 'continues as s-run-2', 'step': '2',
     'kind': 'run', 'at': 'run', 'user_step': None}]}


def progress_report(**more):
    """A `flow next` report with every kind of progress line and two action lines."""
    return dict({
        'flow': 'flow-1', 'kind': 'complex', 'stage': 'steps', 'state': 'active', 'switches': [SWITCH],
        'updates': ['[Story 2: Api · run] ▶ task 1 done\n   Plan: x\n   Done: y'],
        'steps_changed': [{'step': '3', 'from': 'queued', 'to': 'planning', 'title': 'Web'}],
        'closed': [{'qid': 'flow-1.q4', 'state': 'answered', 'question': 'Store?',
                    'answer': {'waited_min': 9.6, 'summary': 'SQLite'}}],
        'lost': [{'session': 's-lost', 'kind': 'run', 'step': '2', 'status': 'running',
                  'log': '/x/output.log'}],
        'steps': {'2': {'title': 'Api'}, '3': {'title': 'Web'}}}, **more)


class UpdateBlock(unittest.TestCase):
    """The progress lines of `flow next` are one fenced block; the action lines stay outside."""

    def block_of(self, text):
        lines = text.splitlines()
        first, last = lines.index(updateblock.FLOW_MARK), lines.index(updateblock.CLOSE_MARK)
        self.assertEqual(lines.count(updateblock.FLOW_MARK), 1)
        return lines[:first], lines[first + 1:last], lines[last + 1:]

    def test_the_progress_lines_are_in_one_block_and_the_action_lines_are_not(self):
        out = progress_report()
        before, block, after = self.block_of(flowwatch.flow_text(out))
        self.assertEqual((block[0], block[-1]), ('```text', '```'))
        body = '\n'.join(block)
        for line in ('ACCOUNT CHANGED: a@x.test → b@x.test · stage run · Story 2',
                     '[Story 2: Api · run] ▶ task 1 done', '   Plan: x', '   Done: y',
                     'Story 3: Web: queued → planning', '⏱ flow-1.q4 no reply in 10 min: '
                     'took "SQLite"'):
            self.assertIn(line, body)
        outside = '\n'.join([*before, *after])
        self.assertNotIn('ACCOUNT CHANGED', outside)
        self.assertNotIn('⏱', outside)
        self.assertNotIn('Story 3', outside)
        self.assertNotIn('LOST', body)
        self.assertTrue(any(line.startswith('LOST session s-lost') for line in after))
        self.assertTrue(any(line.startswith('next: run AP flow next') for line in after))

    def test_the_chat_adds_no_text_to_the_block_of_a_flow(self):
        text = flowwatch.flow_text(progress_report())
        self.assertNotIn(updateblock.OPEN_MARK, text)
        self.assertNotIn('1 to 3', text)
        self.assertIn('add no sentences of your own', updateblock.FLOW_MARK)

    def test_the_lines_to_check_are_the_first_lines_the_head_of_a_switch_and_the_rest(self):
        shown, check = flowtext.progress_lines(progress_report())
        self.assertEqual(check, [
            switchreport.head_line(SWITCH), '[Story 2: Api · run] ▶ task 1 done',
            'Story 3: Web: queued → planning', '⏱ flow-1.q4 no reply in 10 min: took "SQLite"'])
        self.assertEqual(shown[0], switchreport.head_line(SWITCH))
        self.assertIn('   Done: y', shown[-3].splitlines())  # the full update, in the print order
        self.assertEqual(shown[-1], check[-1])

    def test_the_text_does_not_change_the_report_and_the_json_keeps_its_fields(self):
        out = progress_report()
        before = json.dumps(out, sort_keys=True)
        flowwatch.flow_text(out)
        self.assertEqual(json.dumps(out, sort_keys=True), before)
        self.assertEqual(out['updates'], ['[Story 2: Api · run] ▶ task 1 done\n   Plan: x\n   Done: y'])

    def test_the_scanner_reads_the_fenced_blocks_of_a_message(self):
        for text, bodies in (
                ('a\n```text\nx\ny\n```\nb', ['x\ny']),
                ('~~~\nx\n~~~', ['x']),
                ('```text\nx\n```\ntext\n````\ny\n````', ['x', 'y']),
                ('````text\n```\nx\n```\n````', ['```\nx\n```']),  # a shorter fence is text
                ('```text\nx\n~~~\ny\n```', ['x\n~~~\ny']),  # another character is text
                ('   ```text\nx\n   ```  ', ['x']),  # an indent of up to 3 spaces
                ('    ```text\nx\n    ```', []),  # 4 spaces: a code line, no fence
                ('```text\nx\n```z', ['x\n```z']),  # a closing fence has no text after it
                ('```text\nnever closed\nmore', ['never closed\nmore']),
                ('``` a`b\nx', []),  # a backtick in the info string of a backtick fence
                ('no block at all', []), ('', []), (None, [])):
            with self.subTest(text=text):
                self.assertEqual(updateblock.fenced_bodies(text), bodies)

    def test_a_line_with_backticks_gets_a_longer_fence_and_no_line_no_block(self):
        text = flowwatch.flow_text(progress_report(
            switches=[], steps_changed=[], closed=[], lost=[],
            updates=['[plan] ran `x` and ```y```']))
        self.assertIn('````text', text.splitlines())
        self.assertEqual(updateblock.fenced_bodies(text), ['[plan] ran `x` and ```y```'])
        quiet = flowwatch.flow_text(progress_report(
            switches=[], updates=[], steps_changed=[], closed=[], heartbeat=True))
        self.assertNotIn(updateblock.FLOW_MARK, quiet)
        self.assertIn('NO NEWS', quiet)


class FlowNext(Clocked):

    def test_a_replaced_flow_next_reports_nothing_and_keeps_its_findings(self):
        qid = self.add('Accept the epic?', kind='draft', options=None, decision='design')
        self.next()
        questions.shown(qid)
        folder = self.state / 'flows' / self.flow
        cursor = common.read_json(folder / 'seen.json')
        self.clock += 2700  # the reminder is due: the first check of the call finds it
        check = flowwatch.FlowWatch.check

        def replaced(watch_, replay):
            found = check(watch_, replay)
            common.write_json(folder / 'watcher.json', {'pid': 1})
            return found

        with unittest.mock.patch.object(flowwatch.FlowWatch, 'check', replaced):
            self.assertIsNone(self.next())
        self.assertEqual(common.read_json(folder / 'seen.json'), cursor)
        out = self.next()
        self.assertEqual((out['question']['qid'], out['question']['reminder']), (qid, True))


class UnshownDraft(Clocked):
    """The answer of an agent to a draft that nobody saw."""

    def answer(self, qid, by='agent', reason='trivial: it fits the scope', **answer):
        return questions.answer(qid, by=by, reason=reason, **(answer or {'action': 'accept'}))

    def notes(self):
        return [e['text'] for e in common.read_jsonl(
            self.state / 'flows' / self.flow / 'decisions.jsonl') if e['kind'] == 'note']

    def draft(self, decision):
        return self.add('Accept the draft?', kind='draft', options=None, decision=decision)

    def test_it_gets_the_warning_with_each_reason_and_action(self):
        for decision, answer in (('design', {'action': 'accept'}), ('draft', {'action': 'accept'}),
                                 ('design', {'action': 'revise', 'text': 'add a test'})):
            with self.subTest(decision=decision, answer=answer):
                qid = self.draft(decision)
                self.assertIn('was never shown to the user', self.answer(qid, **answer)['warning'])
                self.assertIn(f'answered without showing {qid} to the user', self.notes())

    def test_a_shown_draft_and_the_answer_of_the_user_get_none(self):
        shown, seen = self.draft('design'), self.draft('design')
        questions.shown(shown)
        self.assertNotIn('warning', self.answer(shown))
        self.assertNotIn('warning', self.answer(seen, by='user'))
        self.assertNotIn('warning', self.answer(self.add(), choice=1))  # a routine question
        self.assertEqual(self.notes(), [])


class ChatPosts(Clocked):
    """`flow next` stores the progress lines that the Stop hook looks for in the last message."""

    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())  # a hook changes the folder
        self.to_post = self.state / 'flows' / self.flow / watch.TO_POST

    def stop(self, message):
        """The Stop hook of the owner chat, given its last message; None when it lets it end."""
        common.write_json(common.flow_dir(self.flow) / 'watcher.json', {'pid': os.getpid()})
        data = {'session_id': 'chat-1', 'cwd': str(self.repo)}
        if message is not None:  # a host that gives no message and no transcript
            data['last_assistant_message'] = message
        out = io.StringIO()
        with unittest.mock.patch.object(sys, 'stdin', io.StringIO(json.dumps(data))), \
                unittest.mock.patch.object(hooks, 'time'), contextlib.redirect_stdout(out):
            hooks.cmd_hook(types.SimpleNamespace(event='stop'))
        return json.loads(out.getvalue()) if out.getvalue().strip() else None

    def given(self, **more):
        """The lines that a flow next return with every kind of progress line gives the chat."""
        shown, check = flowtext.progress_lines(progress_report(**more))
        watch.note_to_post(common.flow_dir(self.flow), check)
        return shown, check

    def test_flow_next_stores_a_story_line_and_the_hook_takes_it_in_a_block(self):
        with flows.edit_flow(self.flow) as info:
            info['steps'] = {'1': {'state': 'queued', 'title': 'Api'}}
        self.next()
        self.assertFalse(self.to_post.exists())  # a story that appears queued is no news
        with flows.edit_flow(self.flow) as info:
            info['steps']['1']['state'] = 'planning'
        out = self.next()
        line = 'Story 1: Api: queued → planning'
        self.assertEqual(out['steps_changed'][0]['to'], 'planning')
        self.assertIn(f'```text\n{line}\n```', flowwatch.flow_text(out))
        self.assertEqual(common.read_json(self.to_post)['lines'], [line])
        self.assertIsNone(self.stop('\n'.join(updateblock.block_lines([line])) + '\nIt started.'))
        self.assertFalse(self.to_post.exists())

    def test_every_kind_of_line_in_the_block_passes_also_in_two_blocks(self):
        shown, check = self.given()
        self.assertEqual(len(check), 4)  # a switch, an update, a story line, a ⏱ line
        message = '\n'.join(updateblock.block_lines(shown)) + '\n\nThe run moved on.'
        self.assertIsNone(self.stop(message))
        self.given()
        two = (['```text', *shown[:2], '```', 'It moved.', '```text', *shown[2:], '```'])
        self.assertIsNone(self.stop('\n'.join(two)))

    def test_a_closed_line_outside_a_block_stops_the_chat_once(self):
        shown, check = self.given()
        closed = check[-1]
        self.assertTrue(closed.startswith('⏱'))
        loose = '\n'.join(['```text', *shown[:-1], '```', f'Note: {closed}'])
        out = self.stop(loose)
        self.assertEqual(out['decision'], 'block')
        self.assertIn('not inside a code block', out['reason'])
        self.assertIn(closed, out['reason'])
        self.assertNotIn('not in the last message', out['reason'])
        self.assertNotIn('Story 3', out['reason'])  # the lines in the block are no problem
        self.assertFalse(self.to_post.exists())
        self.assertIsNone(self.stop(loose))  # checked once: never a loop

    def test_a_missing_line_stops_the_chat_once(self):
        shown, check = self.given()
        message = '\n'.join(updateblock.block_lines(shown[1:]))  # no ACCOUNT CHANGED line
        out = self.stop(message)
        self.assertIn('not in the last message', out['reason'])
        self.assertIn(check[0], out['reason'])
        self.assertNotIn('not inside a code block', out['reason'])
        self.assertIsNone(self.stop(message))

    def test_a_host_with_no_way_to_see_the_chat_fails_open(self):
        self.given()
        self.assertIsNone(self.stop(None))
        self.assertTrue(self.to_post.exists())  # it is not checked: the next stop may check it


class LostConductor(Clocked):
    """The one `QUIET WORKER` line that stays: the claim `driver` of a conductor with no lease."""

    def lapse(self, label):
        flows.claim(self.flow, label, 'run')
        self.clock += common.WATCH_GAP_S + 60  # its lease runs out

    def test_a_conductor_with_no_lease_is_reported_once(self):
        self.lapse(conductrec.LABEL)
        out = self.next()
        self.assertEqual([w['worker'] for w in out['lapsed']], [conductrec.LABEL])
        self.assertIn('QUIET WORKER driver (run)', flowwatch.flow_text(out))
        self.assertEqual(self.next()['lapsed'], [])  # the same lapse is not reported again

    def test_a_claim_of_another_label_is_never_reported(self):
        self.lapse('chat-worker')
        self.assertEqual(self.next()['lapsed'], [])


class AccountHook(Clocked):
    """The hooks `prompt` and `session-start` tell a chat that its account changed."""

    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())  # a hook changes the folder
        for name in ('switch', 'stop_supervisor', 'resume'):
            patcher = unittest.mock.patch.object(acctswitch, name)
            self.addCleanup(patcher.stop)
            setattr(self, name, patcher.start())
        self.ap_command = f'"{common.LAUNCHER}"'

    def tearDown(self):
        for call in (self.stop_supervisor, self.resume):  # a hook never moves a session
            call.assert_not_called()
        super().tearDown()

    def folder(self, name):
        return str(Path(self.tmp.name) / 'profiles' / name)

    def record(self, name):
        return account.current({'CLAUDE_CONFIG_DIR': self.folder(name)})

    def hook(self, name, event='prompt', chat='chat-1', **env):
        """What the hook of `chat` says under the account `name`."""
        data, out = json.dumps({'session_id': chat, 'cwd': str(self.repo)}), io.StringIO()
        env = dict(env, CLAUDE_CONFIG_DIR=self.folder(name))
        with unittest.mock.patch.object(sys, 'stdin', io.StringIO(data)), \
                unittest.mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
            hooks.cmd_hook(types.SimpleNamespace(event=event))
        self.switch.assert_not_called()
        text = out.getvalue().strip()
        return json.loads(text)['hookSpecificOutput']['additionalContext'] if text else ''

    def changed(self, *args, **kw):
        """The sentences of the hook text about an account change."""
        text = self.hook(*args, **kw)
        return [f'ACCOUNT CHANGED: {x}' for x in text.split('ACCOUNT CHANGED: ')[1:]]

    def head(self, old, new, *more):
        names = (account.describe(self.record(x)) for x in (old, new))
        return ' · '.join([f"ACCOUNT CHANGED: {' → '.join(names)}", *more]) + '. '

    def files(self):
        return {str(path): (path.stat().st_mtime_ns, path.read_bytes())
                for path in self.state.rglob('*') if path.is_file()}

    def work(self):
        """The chat watched its flow under account a, and a worker has work."""
        self.hook('a')
        flows.claim(self.flow, 'plan-1', 'plan')

    def runner(self, name='20261201-100000-run-aaaa', flow=None, **kw):
        """A session that started under account a."""
        return self.make_session(flow or self.flow, name, account=self.record('a'),
                                 executor='claude', created=self.clock, argv=['ralphex'],
                                 source_repo=common.git_root(self.repo), **kw)

    def unwatched(self):
        """No chat watches the flow any more."""
        self.clock += common.WATCH_GAP_S + 1

    # --- another chat

    def test_another_chat_hears_of_a_stored_switch_only_while_a_session_must_move(self):
        self.work()
        self.hook('b')
        self.unwatched()
        self.assertEqual(self.changed('b', chat='chat-2'), [])
        self.clock -= common.WATCH_GAP_S
        self.runner()
        self.assertEqual(len(self.changed('b', chat='chat-2')), 1)


if __name__ == '__main__':
    unittest.main()

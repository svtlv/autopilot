"""flow recover: the one action that continues each lost part of a flow after a kill.

A lost session is a fake one whose supervisor pid is dead. No chat worker runs a part of a flow:
each item is one that the chat runs itself. Nothing here starts a runner.
"""
import json
import os
from pathlib import Path
import shlex
import sys
import unittest
import unittest.mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'cli'
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
from autopilot_driver import (  # noqa: E402
    account, acctswitch, chataccount, cli, common, conductlaunch, conductrec, flows, guard, journal,
    qcontext, questions, recover, recoverask, recovertext)
from test_autopilot_flows import DESIGN, git  # noqa: E402
from test_autopilot_flowwatch import FlowState, dead_pid  # noqa: E402
from test_autopilot_questions import default_policy  # noqa: E402
from test_autopilot_steps import SMALL  # noqa: E402

ACTIONS = ('finish-op', 'watch', 'resume', 'blocked', 'continue')
PLAN = 'docs/plans/20261201-story.md'
OPEN_PLAN = '# Plan: story\n\n### Task 1: first\n- [ ] a\n\n### Task 2: second\n- [ ] b\n'
TICKED_PLAN = OPEN_PLAN.replace('- [ ] a', '- [x] a')


def files_of(folder):
    """Every file and folder below folder, with its bytes. The lock of the maintenance that Git
    starts in the background after a commit comes and goes by itself: it does not count."""
    return {str(p): p.read_bytes() if p.is_file() else None for p in sorted(folder.rglob('*'))
            if p.name != 'maintenance.lock'}


def ap_words(command):
    """The arguments of an AP command; they must be a command line that the driver takes."""
    name, *words = shlex.split(command)
    assert name == 'AP', command
    cli.build_parser().parse_args(words)
    return words


class Recover(FlowState):
    """A flow, its claims, its sessions (no supervisor) and its journals, in this process."""

    def setUp(self):
        super().setUp()
        default_policy(self)
        self.dead, self.n = dead_pid(), 0

    def simple(self):
        return flows.start_flow('simple', 'add caching', str(self.repo))['flow']

    def epic(self, *done, text=SMALL):
        """A complex flow with its epic branch recorded; the stories done are merged."""
        flow = self.design_flow(text)
        self.edit_flow_json(flow, stage='steps', epic={
            'branch': 'epic/digest', 'worktree': str(self.repo), 'base': self.branch})
        self.set_done(flow, *done)
        return flow

    def story(self, flow, sid, state, **fields):
        """Put a story in a state, with more fields of its record."""
        info = self.flow_json(flow)
        info['steps'][sid].update(state=state, **fields)
        self.edit_flow_json(flow, steps=info['steps'])

    def claim(self, flow, worker, stage):
        """The claim of a worker (the conductor: `driver`), with a lease that ended long ago."""
        flows.claim(flow, worker, stage)
        old = common.now() - common.WATCH_GAP_S - 60
        info = self.flow_json(flow)
        info['workers'][worker].update(claimed=old, renewed=old)
        self.edit_flow_json(flow, workers=info['workers'])
        lease = flows.lease_file(flow, worker)
        common.write_json(lease, dict(common.read_json(lease), t=old, pid=self.dead))

    def add_session(self, flow, kind='run', status='running', live=False, step=None, plan=None,
                    age=600, **meta):
        """A session of the flow that started age seconds ago; its name."""
        self.n += 1
        started = common.now() - age
        sdir = self.make_session(
            flow, f'20261201-1000{self.n:02d}-{kind}-{self.n:04x}', step=step, status=status,
            pid=None if live else self.dead, started=started, kind=kind, created=started,
            argv=['ralphex', PLAN], cli_args=[],
            **{'target': PLAN if kind == 'run' else 'add caching', **meta})
        if plan:
            self.change(sdir.name, 'state.json', plan_file=plan)
        return sdir.name

    def sdir(self, name):
        return self.state / 'sessions' / name

    def change(self, name, file, **fields):
        """Change fields of state.json or session.json of a session."""
        path = self.sdir(name) / file
        common.write_json(path, dict(common.read_json(path), **fields))

    def add_op(self, flow, kind, key=None, params=None, steps=('one', 'two'), done=('one',),
               data=None, session=None):
        """An operation that a kill stopped after its steps done; the path of its journal."""
        folder = journal.ops_dir(sdir=self.sdir(session)) if session \
            else journal.ops_dir(flow=flow)
        with journal.op_lock(folder, kind, key):
            j = journal.begin(folder, kind, key, params=params, steps=steps, data=data)
            for name in done:
                j.step(name, lambda: {})
        return folder / (f'{kind}-{key}.json' if key else f'{kind}.json')

    def ask(self, flow, sender, decision, **kw):
        text = kw.pop('question', 'What now?')
        if kw.get('kind') != 'draft':
            kw.setdefault('options', ['one', 'two'])
        kw.setdefault('recommend', 1)
        return questions.add(flow, sender, text, 'it is needed', decision, **kw)['qid']

    def recover(self, flow):
        """recover.plan, with the rules that hold for every result."""
        before = files_of(self.state), files_of(self.repo)
        out = recover.plan(flow)
        text = recovertext.recover_text(out)
        self.assertEqual((files_of(self.state), files_of(self.repo)), before)  # it only reads
        json.dumps(out)
        stories = [i['step'] for i in out['items'] if i['step'] is not None]
        self.assertEqual(len(stories), len(set(stories)), 'a story has two items')
        self.assertEqual(bool(out['items']), out['why'] is None)
        for item in out['items']:
            self.assertIn(item['action'], ACTIONS)
            self.assertEqual(text.count(f"{item['action'].upper()} "), sum(
                i['action'] == item['action'] for i in out['items']), text)
            for gone in ('worker', 'worker_lives', 'worker_silent', 'replaces', 'restarts', 'brief'):
                self.assertNotIn(gone, item)
            if item['action'] == 'blocked':
                self.assertIsNone(item['command'])
                self.assertTrue(item['user_step'])
                continue
            self.assertNotIn('\n', item['command'])
            self.assertIn(f"run here: {item['command']}", text)
            ap_words(item['command'])
        return out

    def one(self, flow):
        """The only item of the flow."""
        items = self.recover(flow)['items']
        self.assertEqual(len(items), 1, items)
        return items[0]

    def none(self, flow):
        """The flow has nothing to recover; why."""
        out = self.recover(flow)
        self.assertEqual(out['items'], [])
        self.assertIn(f"nothing to recover: {out['why']}", recovertext.recover_text(out))
        return out['why']

    def check(self, item, **expected):
        self.assertEqual({k: item[k] for k in expected}, expected)


class RecoverText(unittest.TestCase):
    """The exact text of a `flow recover` result, with every kind of item that stays."""

    def item(self, action, story, stage, why, **more):
        return {'action': action, 'step': None, 'story': story, 'stage': stage, 'why': why,
                'command': None, 'folder': None, 'session': None, **more}

    def test_every_line_of_each_item(self):
        out = {'flow': 'flow-1', 'kind': 'complex', 'stage': 'steps', 'why': None, 'items': [
            self.item('blocked', None, 'run', 'exact resume lost: x', user_step='Do a.\nThen b.'),
            self.item('finish-op', None, 'plan', 'a kill stopped design-start',
                      command='AP design start d --flow flow-1', folder='/repo'),
            self.item('resume', 'Story 2: Api', 'run', 'session s2 is lost',
                      command='AP resume s2'),
            self.item('watch', 'Story 4', 'run', 'session s4 is live, but nothing watches it',
                      command='AP next s4 --catch-up'),
            self.item('continue', None, 'triage', 'triage is not recorded',
                      command='AP flow kind --flow flow-1 --kind simple')]}
        self.assertEqual(recovertext.recover_text(out).splitlines(), [
            'flow flow-1 · complex · stage steps · 5 to recover',
            '1. BLOCKED (run): exact resume lost: x',
            '   Do a.',
            '   Then b.',
            '2. FINISH-OP (plan): a kill stopped design-start',
            '   in the folder: /repo',
            '   run here: AP design start d --flow flow-1',
            '3. RESUME Story 2: Api (run): session s2 is lost',
            '   run here: AP resume s2',
            '4. WATCH Story 4 (run): session s4 is live, but nothing watches it',
            '   run here: AP next s4 --catch-up',
            '5. CONTINUE (triage): triage is not recorded',
            '   run here: AP flow kind --flow flow-1 --kind simple'])

    def test_no_item_gives_one_line_with_the_reason(self):
        out = {'flow': 'flow-1', 'kind': 'simple', 'stage': 'run', 'why': 'it is done', 'items': []}
        self.assertEqual(recovertext.recover_text(out),
                         'flow flow-1 · simple · stage run · nothing to recover: it is done')


class DesignStage(Recover):
    """The epic before its start: the drafts, the design review."""

    def setUp(self):
        super().setUp()
        self.flow = flows.start_flow('complex', 'build the digest platform',
                                     str(self.repo))['flow']

    def draft(self, action=None, **kw):
        qid = self.ask(self.flow, 'design-1', 'design', kind='draft', question='The draft?')
        if action:
            questions.answer(qid, action=action, by='user', **kw)
        return qid

    def test_a_lost_conductor_gives_one_item_that_starts_it_again(self):
        """The claim `driver` of a conductor: the chat or the watchdog starts it again."""
        self.claim(self.flow, 'driver', 'design')
        conductrec.update(self.flow, state='waiting', stage='design')
        item = self.one(self.flow)
        self.check(item, action='continue', step=None, command=f'AP flow conduct --flow {self.flow}')

    def test_a_flow_with_work_and_no_conductor_gives_no_item_only_the_reason(self):
        out = self.recover(self.flow)
        self.assertEqual(out['items'], [])
        self.assertIn('no conductor runs it', out['why'])


class LostConductor(Recover):
    """A conductor record with work left and a dead process: one item that starts it again."""

    def setUp(self):
        super().setUp()
        patcher = unittest.mock.patch.object(
            conductlaunch, 'start', side_effect=AssertionError('flow recover starts nothing'))
        self.start = patcher.start()
        self.addCleanup(patcher.stop)

    def record(self, flow, state='running', **fields):
        conductrec.update(flow, state=state, pid=self.dead, token='old', **fields)

    def lost(self, flow):
        item = self.one(flow)
        self.check(item, action='continue', step=None, command=f'AP flow conduct --flow {flow}')
        args = cli.build_parser().parse_args(ap_words(item['command']))
        self.assertEqual((args.flow, args.by), (flow, 'user'))
        self.assertIn('its conductor process is lost', item['why'])
        self.start.assert_not_called()
        return item

    def test_a_running_record_with_a_dead_process(self):
        flow = self.epic()
        self.record(flow, 'running', stage='stories')
        self.lost(flow)
        self.assertIn(f'run here: AP flow conduct --flow {flow}',
                      recovertext.recover_text(recover.plan(flow)))

    def test_a_waiting_record_with_a_dead_process(self):
        flow = self.epic()
        self.record(flow, 'waiting')
        self.lost(flow)

    def test_the_stories_of_an_epic_give_no_item(self):
        flow = self.epic()
        self.record(flow)
        self.assertEqual([i['step'] for i in self.recover(flow)['items']], [None])

    def test_a_simple_flow_gives_the_same_item(self):
        flow = self.simple()
        self.record(flow)
        self.lost(flow)

    def test_a_live_conductor_gives_no_item(self):
        flow = self.epic()
        conductrec.update(flow, state='running', pid=os.getpid(), token=common.own_token())
        self.assertIn('its conductor runs it', self.none(flow))

    def test_a_reused_pid_with_another_token_is_a_lost_conductor(self):
        flow = self.epic()
        conductrec.update(flow, state='running', pid=os.getpid(), token='old')
        self.lost(flow)

    def test_a_conductor_that_holds_the_lock_and_wrote_no_pid_gives_no_item(self):
        flow = self.epic()
        self.record(flow)
        with common.file_lock(common.flow_dir(flow) / conductrec.PROCESS_LOCK):
            self.assertIn('its conductor runs it', self.none(flow))
        self.lost(flow)

    def test_a_stopping_flow_gives_no_item_for_a_lost_conductor(self):
        flow = self.epic()
        self.record(flow)
        self.edit_flow_json(flow, state='stopping')
        self.assertEqual(self.recover(flow)['items'], [])

    def test_a_refused_conductor_gives_no_item(self):
        flow = self.epic()
        self.record(flow, refused='the watchdog started the conductor 3 times with no progress')
        self.assertIn('its conductor stopped', self.none(flow))

    def test_a_done_or_stopped_record_gives_no_item(self):
        for state, done in (('done', ('1', '2', '3')), ('stopped', ())):
            with self.subTest(state=state):
                flow = self.epic(*done)
                self.record(flow, state)
                self.none(flow)

    def reopening(self, flow):
        """The one item of a flow that a conductor must open again first."""
        item = self.one(flow)
        self.check(item, action='continue', step=None, command=f'AP flow conduct --flow {flow}')
        self.assertIn('open the flow and start its conductor', item['why'])
        self.start.assert_not_called()

    def test_a_queued_story_of_a_done_record_gives_one_item(self):
        flow = self.epic()
        self.record(flow, 'done')
        self.story(flow, '1', 'running')
        self.add_session(flow, step='1')  # its lost run gets no item: the flow opens first
        self.reopening(flow)

    def test_a_reopening_that_a_kill_stopped_gives_one_item_also_in_a_done_flow(self):
        for state, record in (('done', 'done'), ('done', 'running'), ('active', 'done')):
            with self.subTest(state=state, record=record):
                flow = self.epic()
                self.record(flow, record)
                self.edit_flow_json(flow, state=state, reopening=['1'])
                self.reopening(flow)

    def test_a_stopped_flow_with_the_mark_gives_no_item(self):
        flow = self.epic()
        self.record(flow, 'done')
        self.edit_flow_json(flow, state='stopped', reopening=['1'])
        self.assertEqual(self.none(flow), 'it is stopped')

    def test_a_quiet_flow_keeps_its_output(self):
        for state in ('stopped', 'done'):
            with self.subTest(state=state):
                flow = self.epic('1', '2', '3')
                self.record(flow)
                self.edit_flow_json(flow, state=state)
                self.assertEqual(self.none(flow), f'it is {state}')


class Triage(Recover):

    def test_one_story(self):
        flow = flows.start_flow(None, 'add caching', str(self.repo))['flow']
        qid = self.ask(flow, 'orchestrator', 'triage', options=['one story', 'an epic'])
        questions.answer(qid, choice=1, by='user')
        self.assertIn('--kind simple', self.one(flow)['command'])


class Journals(Recover):
    """An operation that a kill stopped: one item, with the command that finishes it."""

    def setUp(self):
        super().setUp()
        self.flow = self.epic()
        self.story(self.flow, '2', 'failed')
        self.story(self.flow, '1', 'running', worktree=str(self.repo), branch='story-1')

    def test_an_operation_that_runs_now_gives_no_item(self):
        self.add_op(self.flow, 'merge', '1')
        self.check(self.one(self.flow), action='finish-op')
        with journal.op_lock(journal.ops_dir(flow=self.flow), 'merge', '1'):
            self.none(self.flow)
        # the lock that a killed command left
        lock = journal.ops_dir(flow=self.flow) / 'merge-1.lock'
        lock.write_text(json.dumps({'pid': self.dead, 'started': 1}), encoding='utf-8')
        self.check(self.one(self.flow), action='finish-op', stage='merge')


    def test_the_journal_of_the_final_request_gives_no_item_and_hides_no_other(self):
        path = self.add_op(self.flow, 'final-request', steps=(), done=())
        self.none(self.flow)
        saved = path.read_bytes()
        for text in (saved, b'{'):
            path.write_bytes(text)
            if text != saved:  # unreadable: the user must see it
                self.check(self.one(self.flow), action='blocked', step=None)
            self.add_op(self.flow, 'design-start', params={'design': DESIGN})
            self.check(self.one(self.flow), action='finish-op', stage='plan')
            (path.parent / 'design-start.json').unlink()


class SwitchedFlow(Recover):
    """A flow whose chat can change its account (the moves are in test_autopilot_switch.py)."""

    def record(self, name):
        """The account record of the Claude folder `name`."""
        return account.current({'CLAUDE_CONFIG_DIR': str(Path(self.tmp.name) / name)})

    def switch(self, flow, *names, ago=10):
        """The chat uses each of the accounts, the last one since `ago` seconds."""
        self.edit_flow_json(flow, owner='chat-1')
        now = common.now()
        for n, name in enumerate(names, 1):
            at = now - ago - 1000 * (len(names) - n)
            with unittest.mock.patch.object(common, 'now', return_value=at):
                self.assertTrue(chataccount.observe(flow, self.record(name), 'chat-1'))

    def of_chat(self, flow, name='a', **kw):
        """A session of the account `name` that started while the chat had its first account."""
        return self.add_session(flow, account=self.record(name), executor='claude', **kw)

    def outcome(self, flow, name, outcome, text):
        """The outcome of a session in the newest switch."""
        acctswitch.edit_switch(
            flow, self.flow_json(flow)['account_switch']['id'],
            lambda switch: switch.update(sessions={name: {'outcome': outcome, 'text': text}}))

    def is_switch(self, item, *moves):
        """The item is the one of the chat that moves these sessions."""
        self.check(item, action='finish-op', command=f'AP flow next --flow {self.flow} --timeout 0')
        what = f"move {', '.join(moves)}" if moves else 'finish the switch'
        self.assertRegex(item['why'], rf'^the account changed \(.+ → .+\): {what}, then run AP '
                                      'flow recover again$')


class SwitchItem(SwitchedFlow):
    """The sessions that an account switch moves: one item of the chat, and no second one."""

    def setUp(self):
        super().setUp()
        self.flow = self.simple()
        self.write(PLAN, OPEN_PLAN)
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-qm', 'add the plan')

    def op(self, *moves, **done):
        """The journal of a switch that a kill stopped, with these open moves."""
        return self.add_op(self.flow, 'account-switch', params={'switch': 'x'}, data={
            'moves': {**{name: {'parts': ['claude']} for name in moves}, **done}})

    def commit(self):
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-qm', 'task 1')

    def test_a_switch_that_is_settled_or_of_a_stopping_flow_gives_no_item(self):
        s = self.of_chat(self.flow, 'b', live=True)
        self.switch(self.flow, 'a', 'b')
        self.check(self.one(self.flow), action='watch', session=s)
        self.change(s, 'session.json', account=self.record('a'))
        self.is_switch(self.one(self.flow), s)
        self.edit_flow_json(self.flow, state='stopping')
        self.check(self.one(self.flow), action='watch', session=s)


class KeptItems(Recover):
    """The items that stay with no chat worker: resume, the quiet flow and the decision model."""

    def setUp(self):
        super().setUp()
        self.flow = self.simple()
        self.write(PLAN, OPEN_PLAN)
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-qm', 'add the plan')

    def test_a_lost_session_gives_resume_and_a_stopped_one_asks_the_user(self):
        s = self.add_session(self.flow)  # a run with a dead supervisor
        self.check(self.one(self.flow), action='resume', session=s, command=f'AP resume {s}')
        self.change(s, 'state.json', status='stopped')
        self.check(self.one(self.flow), action='blocked')

    def test_a_lost_session_with_a_stop_request_in_its_inbox_asks_the_user(self):
        s = self.add_session(self.flow)
        inbox = self.sdir(s) / 'inbox'
        common.make_dirs(inbox)
        for n, msg in enumerate(({'stop': True}, {'stop_after_task': True}), 1):
            with self.subTest(msg=msg):
                path = inbox / f'{n}.json'
                common.write_json(path, msg)
                item = self.one(self.flow)
                self.check(item, action='blocked', command=None)
                self.assertIn('inbox holds a stop request', item['why'])
                self.assertIn(f'AP resume {s}', item['user_step'])
                path.unlink()
        common.write_json(inbox / '1.json', {'stop_after_task': True})
        common.write_json(inbox / '2.json', {'stop_after_task': False})  # a later cancel
        self.check(self.one(self.flow), action='resume', session=s, command=f'AP resume {s}')

    def test_a_failed_session_with_a_stop_request_in_its_inbox_still_resumes(self):
        s = self.add_session(self.flow, status='failed')  # only a lost session asks the user
        common.make_dirs(self.sdir(s) / 'inbox')
        common.write_json(self.sdir(s) / 'inbox' / '1.json', {'stop': True})
        self.check(self.one(self.flow), action='resume', session=s, command=f'AP resume {s}')

    def test_a_live_session_that_the_chat_watches_gives_no_watch_item(self):
        s = self.add_session(self.flow, live=True)
        self.check(self.one(self.flow), action='watch', session=s)
        common.write_json(self.sdir(s) / 'watcher.json', {'pid': os.getpid(), 'started': common.now()})
        self.none(self.flow)

    def test_a_flow_that_is_done_or_stopped_has_nothing_to_recover(self):
        for state in ('done', 'stopped'):
            self.edit_flow_json(self.flow, state=state)
            self.assertEqual(self.none(self.flow), f'it is {state}')

    def test_a_lost_decision_model_gives_the_chat_one_resume(self):
        d = self.add_session(self.flow, kind='decide')
        self.check(self.one(self.flow), action='resume', session=d, command=f'AP resume {d}')
        self.change(d, 'state.json', status='done')
        self.assertIn('no conductor runs it', self.none(self.flow))

    def test_a_report_model_gives_no_item_and_hides_no_lost_run(self):
        run = self.add_session(self.flow)
        for status in ('running', 'failed', 'stopped'):  # `running`: a lost one
            with self.subTest(status=status):
                self.add_session(self.flow, kind='report', status=status, age=60)
                self.check(self.one(self.flow), action='resume', session=run)
        self.add_session(self.flow, kind='report', live=True, age=60)  # no `watch` item
        self.check(self.one(self.flow), action='resume', session=run)
        self.change(run, 'state.json', status='done')
        self.assertIn('no conductor runs it', self.none(self.flow))


class BlockedQuestions(Recover):
    """`flow recover` asks the owner about each `blocked` item, one time."""

    def setUp(self):
        super().setUp()
        self.flow = self.simple()
        self.write(PLAN, OPEN_PLAN)
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-qm', 'add the plan')
        self.run_id = self.add_session(self.flow, status='stopped')

    def go(self):
        """The result of the command, and the questions of the flow after it."""
        return recovertext.repaired_plan(self.flow), flows.flow_questions(self.flow)

    def test_a_blocked_item_gets_one_question_with_its_details_and_its_context(self):
        out, [q] = self.go()
        [item] = out['items']
        self.assertEqual((item['question'], q['from'], q['decision']), (q['qid'], 'driver', 'recovery'))
        self.assertEqual((q['question'], q['options'], q['recommend']['choice']), (
            f'session {self.run_id} was stopped. Does this work go on?',
            ['Go on with this work', 'Not now: leave it as it is'], 2))
        self.assertIn('Nothing changes', q['context']['effects'][1])
        self.assertIn('so nothing changes', q['context']['no_reply'])
        details = Path(q['details_file']).read_text(encoding='utf-8')
        for part in (item['why'], recoverask.YES_STEP, self.run_id, '`autopilot flow recover --flow'):
            self.assertIn(part, details)
        self.assertIn(f'The step (the details file has the full paths): {recoverask.YES_STEP}',
                      questions.shown(q['qid'])['text'])
        self.assertIn(f"the question of this step: {q['qid']}", recovertext.recover_text(out))
        again, found = self.go()  # it is open
        self.assertEqual((again['items'][0]['question'], len(found)), (q['qid'], 1))
        self.assertEqual(len(list(common.flow_dir(self.flow).glob('blocked-*.md'))), 1)

    def lose_folder(self):
        """The session needs a step of the owner: its folder is gone."""
        gone = self.repo / 'gone'
        self.change(self.run_id, 'session.json', repo=str(gone))
        return gone

    def test_not_now_of_the_owner_ends_the_questions_and_done_or_a_timer_does_not(self):
        self.lose_folder()
        _out, [q] = self.go()
        self.assertEqual(q['options'], [qcontext.DONE, qcontext.NOT_NOW])
        questions.answer(q['qid'], choice=1)  # `Done`, but the item is still there
        _out, found = self.go()
        self.assertEqual(len(found), 2)
        self.assertEqual(Path(found[1]['details_file']).name, 'blocked-2.md')
        questions.settle(found[1], found[1]['recommend'], 'auto', 'no reply')  # the owner was away
        out, found = self.go()
        self.assertEqual((len(found), out['items'][0]['question']), (3, found[2]['qid']))
        questions.answer(found[2]['qid'], choice=2)
        out, found = self.go()
        self.assertEqual((len(found), out['items'][0]['declined']), (3, True))
        text = recovertext.recover_text(out)
        self.assertIn(f"the user wants no change now ({found[2]['qid']}): do nothing", text)
        self.assertNotIn('the question of this step', text)
        self.edit_flow_json(self.flow, superseded=[found[2]['qid']])  # `flow resume`: ask again
        self.assertEqual(len(self.go()[1]), 4)

    def test_go_on_gives_the_resume_of_the_stopped_session(self):
        _out, [q] = self.go()
        questions.answer(q['qid'], choice=1)
        out, found = self.go()
        [item] = out['items']
        self.check(item, action='resume', command=f'AP resume {self.run_id}')
        self.assertIn('the user wants it to go on', item['why'])
        self.assertIn(f'run here: AP resume {self.run_id}', recovertext.recover_text(out))
        self.assertEqual(len(found), 1)

    def test_another_reason_is_another_question_with_no_local_path_and_no_secret(self):
        self.go()
        gone = self.lose_folder()
        _out, [_old, q] = self.go()
        self.assertIn('the folder <local path> of the session is gone', q['question'])
        self.assertIn('make this folder again (git worktree add), then run autopilot flow recover',
                      q['context']['step'])
        self.assertNotIn(str(self.repo), json.dumps(q['context']))
        self.assertIn(str(gone), Path(q['details_file']).read_text(encoding='utf-8'))
        item = {'action': 'blocked', 'step': '2', 'story': 'Story 2', 'stage': 'run', 'session': None,
                'why': 'it needs token=abc123secret', 'user_step': 'Set token=abc123secret again.'}
        recoverask.ask_user({'flow': self.flow, 'items': [item]})
        q = flows.flow_questions(self.flow)[-1]
        self.assertEqual((q['qid'], q['context']['happened'][:26]),
                         (item['question'], 'The work of story 2 stoppe'))
        self.assertNotIn('abc123secret', json.dumps(q)
                         + Path(q['details_file']).read_text(encoding='utf-8'))

    def test_a_quiet_flow_and_a_side_task_get_no_question(self):
        item = {'action': 'blocked', 'step': None, 'story': None, 'stage': 'run', 'why': 'x',
                'user_step': 'y', 'session': None}
        recoverask.ask_user({'flow': self.flow, 'items': [dict(item, side='t1')]})
        for state in flows.QUIET_STATES:
            self.edit_flow_json(self.flow, state=state)
            out = recoverask.ask_user({'flow': self.flow, 'items': [dict(item)]})
            self.assertNotIn('question', out['items'][0])
            self.assertEqual(flows.load_flow(self.flow)['state'], state)
        self.assertEqual(flows.flow_questions(self.flow), [])
        self.assertEqual(list(common.flow_dir(self.flow).glob('blocked-*')), [])

    def test_a_queue_that_refuses_keeps_the_item(self):
        with unittest.mock.patch.object(questions, 'add',
                                        side_effect=questions.QuestionError('the queue is full')):
            out, found = self.go()
        self.assertEqual((out['items'][0]['action'], found), ('blocked', []))
        self.assertIn('a question for the user is missing: the queue is full',
                      recovertext.recover_text(out))
        self.assertEqual(self.go()[0]['items'][0]['question'], flows.flow_questions(self.flow)[0]['qid'])

    def test_a_busy_lock_keeps_the_item_and_asks_nothing(self):
        with common.file_lock(common.flow_dir(self.flow) / 'recover.lock'), \
                unittest.mock.patch.object(recoverask, 'LOCK_S', 0):
            out, found = self.go()
        self.assertEqual((out['items'][0]['action'], found), ('blocked', []))
        self.assertIn('question_error', out)


class ConductedFlow(Recover):
    """A live conductor follows a lost session, and the watchdog restarts it. So the flow gives an item
    only for a session that waits for a step of the owner."""

    def setUp(self):
        super().setUp()
        self.flow = self.epic()
        self.story(self.flow, '1', 'running')
        conductrec.update(self.flow, state='running', pid=os.getpid(), token=common.own_token())
        self.write(PLAN, OPEN_PLAN)
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-qm', 'add the plan')
        self.run_id = self.add_session(self.flow, step='1')
        guard.write(self.sdir(self.run_id), {'branch': self.branch, 'branches': []})

    def item(self):
        [item] = recovertext.repaired_plan(self.flow)['items']
        self.assertEqual((item['action'], item['step'], item['session']),
                         ('blocked', '1', self.run_id))
        [q] = [q for q in flows.flow_questions(self.flow) if flows.unanswered(q)]
        self.assertEqual(q['qid'], item['question'])
        return item, q

    def test_a_lost_session_that_the_watchdog_restarts_gives_no_item(self):
        self.assertIn('its conductor runs it', self.none(self.flow))

    def test_a_session_that_ended_is_work_of_the_conductor(self):
        for status in ('stopped', 'failed'):
            self.change(self.run_id, 'state.json', status=status)
            self.assertIn('its conductor runs it', self.none(self.flow))

    def test_a_folder_on_another_branch_gives_the_question(self):
        guard.write(self.sdir(self.run_id), {'branch': 'story-1', 'branches': []})
        item, q = self.item()
        self.assertIn('not on story-1', item['why'])
        self.assertEqual(q['options'][0], qcontext.DONE)
        self.edit_flow_json(self.flow, state='pausing')  # a held flow gives none
        self.assertEqual(recovertext.repaired_plan(self.flow)['items'], [])

    def test_a_refused_restart_gives_the_question_and_go_on_resumes(self):
        guard.write(self.sdir(self.run_id), {'branch': self.branch, 'branches': [],
                                             'refused': 'the watchdog has another login'})
        item, q = self.item()
        self.assertIn('its restart was refused: the watchdog has another login', item['why'])
        questions.answer(q['qid'], choice=1)
        [item] = recovertext.repaired_plan(self.flow)['items']
        self.check(item, action='resume', command=f'AP resume {self.run_id}')

    def test_a_cut_stop_gives_the_question(self):
        common.write_json(self.sdir(self.run_id) / 'inbox' / '1.json', {'stop': True})
        self.assertIn('holds a stop request', self.item()[0]['why'])


if __name__ == '__main__':
    unittest.main()

"""The end of a long wait of a session: the time of the first loss, the limit of `[limits]`, and the
problem record. No runner, no network and no login is real, and each clock is fake."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'cli'
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402  (the state mirror is off in tests)
from autopilot_driver import common, retry  # noqa: E402
from autopilot_driver.supervisor import login, waits  # noqa: E402
import test_autopilot_login as logincase  # noqa: E402  (a module import: no test runs twice)
import test_autopilot_netwait as netcase  # noqa: E402

A, B = netcase.A, netcase.B
SESSION, OTHER = logincase.A, logincase.B  # of the login tests
FLOW = logincase.FLOW
MIN, HOUR = 60, 3600
CLOCK, CUT_OFF, KILLED = netcase.CLOCK, netcase.CUT_OFF, netcase.KILLED
LOGIN_ERROR = logincase.WRAPPED
CHOICE = {'kind': 'choice', 'question': 'Pick a store', 'options': ['SQLite', 'Files'],
          'free_text': False}


def make_flow(**fields):
    common.write_json(common.flow_dir(FLOW) / 'flow.json',
                      {'flow': FLOW, 'state': 'running', **fields})


def problems():
    return list(retry.problems(FLOW).values())


def notes():
    """Each problem note of the flow log, in order."""
    return [d['problem'] for d in common.read_jsonl(common.flow_dir(FLOW) / 'decisions.jsonl')
            if isinstance(d.get('problem'), dict)]


def ask(sup):
    """The runner asks a question: it got answers of its API."""
    sup.handle_prompt(dict(CHOICE))


def section(number):
    return lambda sup: sections(sup, number)


def sections(sup, number):
    """The runner prints this number of sections."""
    text, sup.buf = sup.buf, ''
    for n in range(1, number + 1):
        sup.buf += f'--- task iteration {n} ---\n'
        sup.scan_line(f'--- task iteration {n} ---')
    sup.buf += text


class Network(netcase.WaitCase):
    """A network that does not come back."""

    def setUp(self):
        super().setUp()
        self.online = [False]
        autopilot_fence.limits(self, network_wait='2h')

    def cut_off(self, *script, **meta):
        """A session whose attempts are the ones of script; each later one has no network."""
        return self.session(*script, *[CUT_OFF] * 20, **meta)

    def later(self, seconds, then=None):
        """An action of an attempt: the runner works for this time, then does the rest."""
        def action(sup):
            self.clock += seconds
            if then:
                then(sup)
        return action

    def test_the_wait_ends_with_one_problem_record(self):
        make_flow()
        sup = self.cut_off(flow=FLOW, step='3')
        sup.run()
        self.assertEqual((sup.state['status'], sup.state['restarts']), ('failed', []))
        failed = self.event(sup, 'failed')
        self.assertEqual((failed['category'], failed['reason']), ('network', 'no network for 2h'))
        self.assertGreaterEqual(self.clock - CLOCK, 2 * HOUR)
        self.assertLess(self.clock - CLOCK, 2 * HOUR + 6 * MIN)
        note, = notes()
        self.assertEqual({key: note[key] for key in ('id', 'state', 'what', 'tries', 'action')}, {
            'id': f'network:3:{A}', 'state': 'open', 'what': 'no network for 2h',
            'tries': [CLOCK], 'action': f'AP resume {A}'})

    def test_a_kill_after_the_record_gives_no_second_one(self):
        make_flow()
        sup = self.cut_off(flow=FLOW, step='3')
        real = sup.event

        def event(kind, **data):
            if kind == 'failed':
                raise logincase.Killed()
            real(kind, **data)
        with mock.patch.object(sup, 'event', event), self.assertRaises(logincase.Killed):
            sup.run()
        state = dict(common.read_json(self.folder(A) / 'state.json'), pid=self.gone.pid)
        self.assertNotEqual(state['status'], 'failed')  # it reads as lost: the watchdog resumes it
        sup = self.cut_off(state=state, flow=FLOW, step='3')
        sup.run()
        self.assertEqual(sup.state['status'], 'failed')
        self.assertEqual([(note['id'], note['number']) for note in notes()],
                         [(f'network:3:{A}', 1)])

    def test_the_next_session_that_is_done_solves_the_problems_of_its_subject_only(self):
        make_flow()
        for subject in ('3', '4'):
            retry.problem(FLOW, 'network', subject, A, 'no network for 2h')
        retry.problem(FLOW, 'login', '3', A, 'no claude login for 2h')
        retry.problem(FLOW, 'ci', '3', 'c0ffee', 'the checks failed')
        self.session(sid=B, flow=FLOW, step='3').run()
        self.assertEqual({note['id']: note['state'] for note in problems()}, {
            f'network:3:{A}': 'solved', f'login:3:{A}': 'solved', f'network:4:{A}': 'open',
            'ci:3:c0ffee': 'open'})
        solved = next(note for note in problems() if note['id'] == f'network:3:{A}')
        self.assertEqual(solved['solved_by'], f'session {B}')

    def test_a_session_that_fails_solves_nothing(self):
        make_flow()
        retry.problem(FLOW, 'network', '3', A, 'no network for 2h')
        self.session(KILLED, sid=B, flow=FLOW, step='3').run()
        self.assertEqual([note['state'] for note in problems()], ['open'])

    def test_the_subject_is_the_story_the_design_or_the_flow(self):
        for info, meta, subject in (
                ({}, {'step': 4}, '4'), ({'kind': 'simple'}, {}, 'simple'), ({}, {}, 'flow'),
                ({}, {'mode': 'design', 'kind': 'plan'}, 'design'),
                ({'kind': 'complex'}, {'mode': 'design-review', 'kind': 'plan'}, 'design')):
            with self.subTest(info=info, meta=meta):
                sup = self.session(flow=FLOW, **meta)
                self.assertEqual(sup.wait_subject(info), subject)

    def test_a_session_with_no_flow_uses_the_config_of_its_repository(self):
        repo = self.dir / 'source'
        common.write_text_atomic(common.make_dirs(repo / '.autopilot') / 'config',
                                 '[limits]\nnetwork_wait = 1h\n')
        sup = self.cut_off(flow='flow-20261224-100000-none', limits_repo=str(repo))
        sup.run()
        self.assertEqual(self.event(sup, 'failed')['reason'], 'no network for 1h')
        self.assertFalse((self.dir / 'state/flows').exists())

    def test_a_new_value_applies_while_the_wait_lasts(self):
        sup = self.cut_off()
        slept = []

        def sleep(delay):
            slept.append(delay)
            if len(slept) == 3:
                autopilot_fence.limits(self, network_wait='10m')
            return self.sleep(delay)
        sup.sleep_interruptible = sleep
        sup.run()
        self.assertEqual(self.event(sup, 'failed')['reason'], 'no network for 10m')
        self.assertLess(self.clock - CLOCK, 20 * MIN)

    def test_the_sleep_of_the_machine_does_not_count(self):
        self.machine = {2: 5 * HOUR}
        sup = self.cut_off()
        sup.run()
        self.assertEqual(self.event(sup, 'failed')['reason'], 'no network for 2h')
        self.assertGreaterEqual(self.clock - CLOCK, 7 * HOUR)

    def test_a_flow_log_that_cannot_be_written_does_not_stop_the_end(self):
        make_flow()
        sup = self.cut_off(flow=FLOW, step='3')
        with mock.patch.object(retry, 'problem', side_effect=common.LockTimeout('busy')):
            sup.run()
        self.assertEqual(sup.state['status'], 'failed')
        self.assertIn('busy', self.event(sup, 'error')['line'])

    def test_a_prompt_of_a_plan_session_gives_the_next_loss_a_new_time_and_one_more_error_not(self):
        self.online = [True, True, True, False]
        seen = []

        def look(then=None):
            def action(sup):
                seen.append(dict(sup.state.get('lost') or {}))
                if then:
                    then(sup)
            return action
        sup = self.cut_off(
            CUT_OFF,
            (CUT_OFF, 1, look(section(1))),              # one more error: the same wait
            (CUT_OFF, 1, look(self.later(3 * HOUR, ask))),  # a prompt: another loss
            (CUT_OFF, 1, look()), kind='plan')
        sup.run()
        first, same, new = (found['network'] for found in seen)
        self.assertEqual((first, same), (CLOCK, CLOCK))
        self.assertGreater(new, CLOCK + 3 * HOUR)
        self.assertGreaterEqual(self.clock - new, 2 * HOUR)
        self.assertEqual([k for k in self.kinds(sup) if k.startswith('network')],
                         ['network', 'network-restored', 'network'])
        self.assertEqual(sup.state['status'], 'failed')


class Signs(netcase.WaitCase):
    """Which events end which loss."""

    def left(self, kind, action=None, **data):
        """The losses that stay after this event."""
        sup = self.session()
        for loss in waits.KINDS:
            sup.note_loss(loss)
        if action:
            action(sup)
        else:
            sup.event(kind, **data)
        return sorted(sup.state.get('lost') or {})

    def test_each_event(self):
        every = ['login', 'network', 'usage']
        for kind, stay in (('task-done', []), ('task-waiting', []), ('commit', []), ('done', []),
                           ('limit', ['login', 'usage']), ('login', ['login', 'usage']),
                           ('started', every), ('section', every), ('error', every),
                           ('limit-retry', every), ('restart', every)):
            with self.subTest(kind=kind):
                # an event of the network ends its record too, so give the wait one
                self.assertEqual(self.with_record(kind), stay)

    def with_record(self, kind):
        def action(sup):
            sup.state['network'] = {'tool': 'claude', 'since': CLOCK, 'slept': 0, 'pauses': 0,
                                    'done': None, 'started': None}
            sup.event(kind)
        return self.left(kind, action)

    def test_a_prompt_of_the_runner_ends_a_login_loss_and_the_prompt_of_the_pause_does_not(self):
        self.assertEqual(self.left('waiting', prompt=dict(CHOICE, id=1)), ['network'])
        self.assertEqual(self.left('waiting', prompt={'kind': 'text', 'login': 'claude', 'id': 1}),
                         ['login', 'network', 'usage'])

    def test_the_second_section_of_an_attempt_and_not_the_first_one(self):
        self.assertEqual(self.left('section', section(1)), ['login', 'network', 'usage'])
        self.assertEqual(self.left('section', section(2)), ['network'])


class Restored(netcase.WaitCase):
    """The next supervisor of a lost one keeps the time of the first loss."""

    def lost(self, **state):
        return {'status': 'restarting', 'pid': self.gone.pid, 'seq': 4, 'last_seq': 4,
                'events': [], 'attempt': 3, 'restarts': [], **state}

    def record(self, since):
        return {'tool': 'claude', 'since': since, 'slept': 0, 'pauses': 2, 'done': None,
                'started': None}

    def test_the_network_wait_ends_at_the_time_of_the_first_supervisor(self):
        autopilot_fence.limits(self, network_wait='2h')
        self.online = [False]
        since = CLOCK - 2 * HOUR + 10 * MIN
        sup = self.session(state=self.lost(network=self.record(since), lost={'network': since}))
        sup.run()
        self.assertEqual((sup.state['status'], self.attempts), ('failed', []))
        self.assertLess(self.clock - CLOCK, 20 * MIN)

    def test_the_state_of_an_older_cli_gives_the_times_of_its_records(self):
        sup = self.session(state=self.lost(network=self.record(CLOCK - 5), login={
            'tool': 'claude', 'since': CLOCK - 7, 'first': None, 'qid': None}))
        self.assertEqual(sup.state['lost'], {'network': CLOCK - 5, 'login': CLOCK - 7})

    def test_a_session_that_ended_gives_no_time(self):
        sup = self.session(state=self.lost(status='failed', lost={'network': CLOCK - 5}))
        self.assertNotIn('lost', sup.state)

    def test_another_account_keeps_the_time_of_the_network_only(self):
        old = {'claude_config_dir': '/a', 'codex_home': 'default', 'orca_profile': 'default',
               'account_id': 'aaa'}
        new = dict(old, claude_config_dir='/b', account_id='bbb')
        times = {'usage': CLOCK - 5, 'login': CLOCK - 6, 'network': CLOCK - 7}
        for limit, account, stay in (
                (None, new, ['network']), (None, old, ['login', 'network', 'usage']),
                ({'tool': 'claude'}, new, ['network']),
                ({'tool': 'codex'}, new, ['network', 'usage'])):  # the Codex account is the same
            with self.subTest(limit=limit, account=account['claude_config_dir']):
                self.session(sid=A, state=self.lost(lost=times, limit=limit), account=old)
                sup = self.session(sid=B, restore_from=A, account=account)
                self.assertEqual(sorted(sup.state['lost']), stay)


class Login(logincase.LoginCase):
    """A login that does not come back."""

    def setUp(self):
        super().setUp()
        self.clock = CLOCK
        self.step_s = 10 * MIN  # how long one poll of the pause takes
        for module in (login, waits):
            patcher = mock.patch.object(module, 'now', lambda: self.clock)
            patcher.start()
            self.addCleanup(patcher.stop)
        autopilot_fence.limits(self, login_wait='2h')

    def tick(self, seconds):
        self.clock += self.step_s
        super().tick(seconds)

    def test_the_pause_ends_with_no_runner_and_takes_its_question_back(self):
        sup = self.session(step='3')
        sup.run()
        self.assertEqual((sup.state['status'], self.attempts), ('failed', [SESSION]))
        failed = self.event(sup, 'failed')
        self.assertEqual((failed['category'], failed['reason']),
                         ('login', 'no claude login for 2h'))
        self.assertEqual(self.clock - CLOCK, 2 * HOUR)
        self.assertNotIn('login', sup.state)
        question, = self.asked()
        self.assertEqual(question['state'], 'cancelled')
        note, = notes()
        self.assertEqual((note['id'], note['state'], note['tries']),
                         (f'login:3:{SESSION}', 'open', [CLOCK]))
        self.assertIn('claude auth login', note['action'])
        self.assertNotIn('Person', str(note))

    def test_another_session_that_waits_keeps_the_question(self):
        common.make_dirs(self.folder(OTHER))
        common.write_json(self.folder(OTHER) / 'session.json', {'flow': FLOW})
        sup = self.session()

        def other_waits():
            common.write_json(self.folder(OTHER) / 'state.json', {
                'status': 'restarting', 'login': {'qid': self.open_question()['qid']}})
        self.actions = [other_waits]
        sup.run()
        self.assertEqual(sup.state['status'], 'failed')
        self.assertEqual(self.open_question()['state'], 'open')

    def test_a_session_with_no_flow_closes_its_own_prompt_and_writes_no_record(self):
        sup = self.session(flow='flow-20261208-110000-none')
        sup.run()
        self.assertEqual((sup.state['status'], sup.state['waiting']), ('failed', None))
        self.assertEqual(notes(), [])

    def test_a_login_that_works_at_the_last_look_goes_on(self):
        sup = self.session()
        good = dict(logincase.LOGGED_OUT, code=0, loggedIn=True)
        self.actions = [lambda: None] * 10 + [lambda: self.status('claude', good)]
        sup.run()
        self.assertEqual((sup.state['status'], self.attempts), ('done', [SESSION, SESSION]))
        self.assertEqual(self.event(sup, 'login-restored')['how'], 'status')

    def test_one_more_refusal_keeps_the_time_and_asks_no_more_after_the_end(self):
        def much_later():
            self.clock = CLOCK + 3 * HOUR
            self.answer()
        sup = self.session(attempts=[(LOGIN_ERROR, 1, None)] * 2)
        self.actions = [much_later]
        sup.run()
        self.assertEqual((sup.state['status'], self.attempts), ('failed', [SESSION, SESSION]))
        self.assertEqual(len(self.asked()), 1)
        self.assertEqual(notes()[0]['tries'], [CLOCK])

    def test_a_plan_session_that_came_to_a_prompt_has_a_new_time_at_the_next_loss(self):
        sup = self.session(attempts=[(LOGIN_ERROR, 1, None)] * 2 + [('', 0, None)], kind='plan')
        seen, real = [], sup.attempt

        def attempt():
            code = real()
            if len(self.attempts) == 2:  # the login works, and the runner comes to a prompt
                ask(sup)
                seen.append(sup.state.get('lost'))
                self.clock += 3 * HOUR
            return code
        self.actions = [self.answer, lambda: seen.append(dict(sup.state['lost'])), self.answer]
        with mock.patch.object(sup, 'attempt', attempt):
            sup.run()
        self.assertEqual(sup.state['status'], 'done')
        cleared, second = seen
        self.assertIsNone(cleared)
        self.assertGreaterEqual(second['login'], CLOCK + 3 * HOUR)

    def test_the_next_supervisor_ends_the_pause_at_the_time_of_the_first_one(self):
        gone = subprocess.Popen([sys.executable, '-c', 'pass'])
        gone.wait()
        since = CLOCK - HOUR - 30 * MIN
        sup = self.session(attempts=[], state={
            'status': 'restarting', 'pid': gone.pid, 'seq': 4, 'last_seq': 4, 'events': [],
            'attempt': 1, 'restarts': [], 'lost': {'login': since},
            'login': {'tool': 'claude', 'since': since, 'first': None, 'qid': None}})
        sup.run()
        self.assertEqual((sup.state['status'], self.attempts), ('failed', []))
        self.assertEqual(self.clock - CLOCK, HOUR)  # one status check in an hour (CHECK_S)
        self.assertEqual(notes()[0]['tries'], [since])


if __name__ == '__main__':
    unittest.main()

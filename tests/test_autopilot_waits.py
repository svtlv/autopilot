"""The end of a long wait of a session: the time of the first loss, the limit of `[limits]`, and the
problem record; and the resume at the reset of a usage limit. No runner, no network and no login is
real, and each clock is fake."""
import json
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
from autopilot_driver import account, common, quotadisk, retry, supervisor  # noqa: E402
from autopilot_driver import watchdog  # noqa: E402
from autopilot_driver.supervisor import limits, login, waits  # noqa: E402
import test_autopilot  # noqa: E402  (a module import: no test runs twice)
from test_autopilot_guard import own_sleep  # noqa: E402
import test_autopilot_login as logincase  # noqa: E402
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

    def test_no_pause_goes_past_the_end_of_the_wait(self):
        autopilot_fence.limits(self, network_wait='1m')
        sup = self.cut_off()
        sup.run()
        self.assertEqual((sup.state['status'], self.sleeps, self.clock - CLOCK),
                         ('failed', [30, 30], MIN))

    def test_the_last_check_at_the_end_of_the_wait_can_start_the_runner(self):
        autopilot_fence.limits(self, network_wait='1m')
        sup = self.session(CUT_OFF)
        self.online = [False, True]
        sup.run()
        self.assertEqual((sup.state['status'], self.clock - CLOCK), ('done', MIN))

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
        for cause in retry.NETWORK_CAUSES:  # of the conductor: a done session shows no push
            retry.problem(FLOW, 'network', '3', cause, 'no network for 2h')
        self.session(sid=B, flow=FLOW, step='3').run()
        self.assertEqual({note['id']: note['state'] for note in problems()}, {
            f'network:3:{A}': 'solved', f'login:3:{A}': 'solved', f'network:4:{A}': 'open',
            'ci:3:c0ffee': 'open', 'network:3:publish': 'open', 'network:3:merge': 'open'})
        solved = next(note for note in problems() if note['id'] == f'network:3:{A}')
        self.assertEqual(solved['solved_by'], f'session {B}')

    def test_a_busy_flow_log_does_not_stop_a_run_that_is_done(self):
        make_flow()
        retry.problem(FLOW, 'network', '3', A, 'no network for 2h')
        sup = self.session(sid=B, flow=FLOW, step='3')
        with mock.patch.object(retry, 'solved', side_effect=common.LockTimeout('busy')):
            sup.run()
        self.assertEqual(sup.state['status'], 'done')

    def test_the_wait_ends_also_when_the_check_passes_and_the_runner_still_fails(self):
        make_flow()
        self.online = [True]
        autopilot_fence.limits(self, network_wait='10m')
        sup = self.session(*[CUT_OFF] * 40, flow=FLOW, step='3')
        sup.run()
        self.assertEqual((sup.state['status'], sup.state['restarts']), ('failed', []))
        self.assertEqual(self.event(sup, 'failed')['reason'], 'no network for 10m')
        self.assertEqual(len(notes()), 1)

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

    def test_a_section_counts_only_past_the_point_of_the_loss(self):
        for number, stay in ((2, ['login', 'network', 'usage']), (3, ['network'])):
            with self.subTest(section=number):
                sup = self.session()
                sections(sup, 2)  # the loss comes at the second section
                for loss in waits.KINDS:
                    sup.note_loss(loss)
                sup.buf = ''  # the next attempt
                sections(sup, number)
                self.assertEqual(sorted(sup.state['lost']), stay)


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

    def test_the_usage_wait_of_an_older_cli_keeps_its_start(self):
        waits = {'since': CLOCK - HOUR, 'tool': 'claude', 'next_retry_at': CLOCK + MIN}
        for sid, state, expected in (
                (A, {'limit': waits, 'updated': CLOCK - MIN}, {'usage': CLOCK - HOUR}),
                # its retry worked since then, or a CLI with `lost` saw the work go on
                (B, {'limit': waits, 'updated': CLOCK + HOUR}, None),
                ('20261209-100000-run-000c', {'limit': waits, 'lost_at': {'usage': 0}}, None)):
            with self.subTest(state=state):
                sup = self.session(sid=sid, state=self.lost(**state))
                self.assertEqual(sup.state.get('lost'), expected)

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


class UsageCase(netcase.WaitCase):
    """A usage limit. The record of the CLI on disk is a file of the test."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(limits, 'now', lambda: self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.home = self.dir / 'claude-home'
        self.account = account.current({'CLAUDE_CONFIG_DIR': str(self.home)})
        make_flow()

    def usage(self, *script, **meta):
        """A session of the flow with these attempts; then one is done."""
        return self.session(*script, **{'flow': FLOW, 'step': '3', 'max_restarts': 5,
                                        'account': self.account, **meta})

    @staticmethod
    def refusal(resets=''):
        return f"agrouter: You've hit your limit; weekly subscription quota exhausted{resets}"

    def at(self, seconds):
        """The reset time in this many seconds, as the router prints it."""
        return f'; resets at {quotadisk.iso_text(self.clock + seconds)}'

    def limited(self, reset=None, text='', first=None):
        """An attempt that exits on a usage limit. reset: the seconds until its reset time; text:
        the reset as the CLI writes it; first: what the runner does before."""
        def action(sup):
            if first:
                first(sup)
            line = self.refusal(text if reset is None else self.at(reset))
            sup.buf += f'{line}\n'
            sup.scan_line(line)
        return '', 1, action

    def on_disk(self, reset):
        """The CLI recorded a refusal that ends in this many seconds."""
        record = {'timestamp': quotadisk.iso_text(self.clock),
                  'rate_limit_info': {'status': 'rejected', 'resetsAt': self.clock + reset}}
        common.write_text_atomic(common.make_dirs(self.home / 'projects/p') / 't.jsonl',
                                 json.dumps(record) + '\n')

    def categories(self, sup):
        return [r['category'] for r in sup.state['restarts']]

    def times(self):
        """The start of each attempt, in seconds after the first one."""
        return [at - CLOCK for at, _argv in self.attempts]

    def run_it(self, reset=None, free=None, sleeps=None, message=None, refuse=None,
               broken=None, **meta):
        """Run a session whose runner gets a refusal at each try, until the time `free`. reset:
        the time that a refusal names; sleeps: {time: how long the machine sleeps then}. All
        times are seconds after the start. message: a message in the inbox. refuse: the lines of a
        refusal, in place of the ones of Claude; broken: the break of the external review, in place
        of one that ends the review and leaves the runner to finish. A runner of a run with no
        external review is done at its next try. The supervisor."""
        sup = self.usage(**meta)
        if message:
            common.write_json(sup.sdir / 'inbox' / '1.json', message)
        case, sleeps, self.tries, self.stops = self, dict(sleeps or {}), [], []
        self.breaks = []

        def claude(sup, t):
            named = '' if reset is None else case.at(reset - t)
            sup.scan_line(case.refusal(named))
            sup.scan_line('rate limit detected: "You\'ve hit your limit" in claude '
                          'output, waiting 15m0s before retry...')

        def break_review():
            self.breaks.append(self.clock - CLOCK)
            if broken:
                broken(sup)
            else:
                sup.proc.rc = sup.proc.returncode = 0

        class Runner(test_autopilot.FakeProc):
            def poll(self):
                t = case.clock - CLOCK
                if self.rc is None and t >= (case.tries[-1] + 15 * MIN if case.tries else 0):
                    case.tries.append(t)
                    if sup.state.get('skip_external') or free is not None and t >= free:
                        sup.scan_line('continuing the task')
                        self.rc = self.returncode = 0
                    elif refuse:
                        refuse(sup)
                    else:
                        claude(sup, t)
                return self.rc

        def kill_child():
            self.stops.append(self.clock - CLOCK)
            sup.scan_line('the runner was interrupted')  # its last line is no sign of work
            sup.proc.rc = sup.proc.returncode = 0

        def sleep(_seconds):
            self.clock += 5 * MIN + sleeps.pop(self.clock - CLOCK, 0)
        with mock.patch.object(sup, 'attempt',
                               lambda: supervisor.core.SupervisorCore.attempt(sup)), \
                mock.patch.object(sup, 'spawn', lambda: setattr(sup, 'proc', Runner(rc=None))), \
                mock.patch.object(sup, 'kill_child', kill_child), \
                mock.patch.object(sup, 'break_external_review', break_review), \
                mock.patch.object(sup, 'track_progress'), \
                mock.patch.object(supervisor.core, 'PROGRESS_S', 0), \
                own_sleep(supervisor.core, sleep):
            sup.run()
        self.assertEqual(sup.state['restarts'], [])
        return sup

    def assert_failed(self, sup, reason):
        """It failed on the limit with this reason: the agent has it, and the flow one problem."""
        self.assertEqual((sup.state['status'], sup.state['limit']['handled_by']),
                         ('failed', 'agent'))
        failed = self.event(sup, 'failed')
        self.assertEqual(failed['category'], 'limit')
        self.assertIn(reason, failed['reason'])
        note, = notes()
        self.assertEqual((note['id'], note['state'], note['what']),
                         (f'usage:3:{A}', 'open', failed['reason']))
        self.assertIn(f'AP resume {A}', note['action'])
        return note


USAGE = "You've hit your usage limit"
REVIEW = 'codex iteration 1'


def rule(text='rule: skip-review'):
    common.log_decision(common.flow_dir(FLOW), kind='decision', by='user', text=text)


def say(sup, *lines):
    for line in lines:
        sup.buf += f'{line}\n'
        sup.scan_line(line)


def waits_line(sup, tool='codex', pattern=USAGE, section=REVIEW):
    """The runner comes to this section and waits there on a limit of this tool."""
    if sup.state.get('section') != section:
        say(sup, f'--- {section} ---')
    say(sup, f'rate limit detected: "{pattern}" in {tool} output, waiting 15m0s before retry...')


def ends_line(tool='codex', pattern=USAGE, first=None):
    """An attempt of a runner that does not wait: it ends on the limit in the external review."""
    def action(sup):
        if first:
            first(sup)
        say(sup, f'--- {REVIEW} ---', f'error: detected "{pattern}" in {tool} output',
            f"run '{tool} /status' for more information",
            f'error: runner: external review loop: {tool} execution: detected limit pattern: '
            f'"{pattern}"')
    return '', 1, action


class ReviewCase(UsageCase):
    """A usage limit in the external review. reset: the seconds from the start to the time that
    the record of the CLI gives, else it gives none."""

    def disk(self, reset=None):
        patcher = mock.patch.object(limits.wakeplan, 'disk_reset',
                                    return_value=None if reset is None else CLOCK + reset)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_with_real_sleep(self, sup, during):
        """Run sup with the sleep of the driver on the fake clock: each pause takes 5 minutes, and
        `during` runs at the first one."""
        del sup.sleep_interruptible
        pauses = []

        def pause(_seconds):
            if not pauses:
                during(sup)
            pauses.append(self.clock)
            self.clock += 5 * MIN
        with mock.patch.object(supervisor.core, 'now', lambda: self.clock), \
                own_sleep(supervisor.core, pause):
            sup.run()

    def assert_skipped(self, sup):
        self.assertEqual((sup.state['status'], sup.state.get('skip_external'),
                          sup.state.get('limit'), sup.state.get('lost')), ('done', True, None, None))
        self.assertIn('codex limit', sup.state['no_review'])
        self.assertEqual(notes(), [])
        said = [d for d in common.read_jsonl(sup.sdir / 'decisions.jsonl')
                if 'no external review' in d['text']]
        self.assertEqual([d['kind'] for d in said], ['recovery'])

    def assert_not_skipped(self, sup):
        self.assertNotIn('skip_external', sup.state)
        self.assertNotIn('no_review', sup.state)
        self.assertNotIn('review-skipped', self.kinds(sup))


class WaitingReview(ReviewCase):
    """A runner that waits on the limit of the external review itself."""

    def review(self, reset=None, free=None, **line):
        self.disk(reset)
        return self.run_it(free=free, refuse=lambda sup: waits_line(sup, **line))

    def test_a_short_limit_with_the_rule_ends_the_review_at_once(self):
        rule()
        sup = self.review(reset=5 * HOUR)
        self.assert_skipped(sup)
        self.assertEqual((self.breaks, self.stops, len(self.tries)), ([0], [], 1))
        self.assertNotIn('limit-cleared', self.kinds(sup))

    def test_a_long_limit_with_no_rule_ends_the_review_at_once(self):
        sup = self.review(reset=30 * HOUR)
        self.assert_skipped(sup)
        self.assertEqual((self.breaks, self.stops), ([0], []))

    def test_an_unknown_reset_ends_the_review_at_the_end_of_the_wait(self):
        autopilot_fence.limits(self, usage_wait='50m')
        sup = self.review()
        self.assert_skipped(sup)
        self.assertEqual((self.breaks, self.stops), ([50 * MIN], []))

    def test_a_short_limit_with_no_rule_waits(self):
        sup = self.review(reset=5 * HOUR, free=5 * HOUR)
        self.assertEqual((sup.state['status'], self.breaks), ('done', []))
        self.assert_not_skipped(sup)

    def test_a_claude_limit_in_the_review_is_never_skipped(self):
        rule()
        sup = self.review(reset=25 * HOUR, tool='claude')
        self.assertEqual(self.breaks, [])
        self.assert_not_skipped(sup)
        self.assert_failed(sup, 'after the end of the wait (24h)')

    def test_a_codex_limit_outside_the_review_waits(self):
        rule()
        sup = self.review(reset=5 * HOUR, free=5 * HOUR, section='task iteration 1')
        self.assertEqual((sup.state['status'], self.breaks), ('done', []))
        self.assert_not_skipped(sup)

    def test_a_short_error_waits_also_with_the_rule(self):
        rule()
        for pattern in ('429 Too Many Requests', 'Selected model is at capacity'):
            with self.subTest(pattern=pattern):
                self.clock = CLOCK
                sup = self.review(reset=5 * HOUR, free=5 * HOUR, pattern=pattern)
                self.assertEqual((sup.state['status'], self.breaks), ('done', []))
                self.assert_not_skipped(sup)

    def test_a_short_error_that_lasts_too_long_ends_the_review(self):
        sup = self.review(reset=30 * HOUR, pattern='429 Too Many Requests')
        self.assert_skipped(sup)

    def test_windows_starts_the_runner_again_without_the_review(self):
        rule()
        self.disk(5 * HOUR)
        killed = []

        def kill_tree(pid, **_kwargs):
            killed.append(pid)
            current.proc.rc = current.proc.returncode = 1

        def windows(sup):
            nonlocal current
            current = sup
            with mock.patch.object(common, 'WINDOWS', True), \
                    mock.patch.object(common, 'kill_tree', kill_tree):
                supervisor.core.SupervisorCore.break_external_review(sup)
        current = None
        sup = self.run_it(refuse=waits_line, broken=windows)
        self.assert_skipped(sup)
        self.assertEqual((killed, sup.state['attempt'], sup.restart_now), ([0], 2, False))
        self.assertEqual(self.event(sup, 'review-skipped')['how'],
                         'restart without external review')


class EndedReview(ReviewCase):
    """A runner with no wait on a limit: it ends on the limit of the external review."""

    def session_of(self, reset, max_restarts=5, **line):
        """The supervisor, not yet run; `second` gets `skip_external` of the second attempt."""
        self.disk(reset)
        self.second = []
        look = ('', 0, lambda sup: self.second.append(sup.state.get('skip_external')))
        return self.usage(ends_line(**line), look, max_restarts=max_restarts)

    def review(self, reset=None, **kwargs):
        sup = self.session_of(reset, **kwargs)
        sup.run()
        return sup

    def assert_restarted_at_once(self, sup):
        self.assert_skipped(sup)
        self.assertEqual((self.times(), self.sleeps, self.second), ([0, 0], [], [True]))
        self.assertEqual(sup.state['restarts'], [])
        self.assertEqual(self.event(sup, 'review-skipped')['how'],
                         'restart without external review')

    def test_the_rule_starts_the_runner_again_without_the_review(self):
        rule()
        self.assert_restarted_at_once(self.review(reset=5 * HOUR))

    def test_a_long_limit_with_no_rule_does_the_same(self):
        self.assert_restarted_at_once(self.review(reset=30 * HOUR))

    def test_a_short_limit_with_no_rule_waits_for_the_reset(self):
        sup = self.review(reset=5 * HOUR)
        self.assertEqual((sup.state['status'], self.times()), ('done', [0, 5 * HOUR + MIN]))
        self.assert_not_skipped(sup)

    def test_a_claude_limit_in_the_review_is_never_skipped(self):
        rule()
        sup = self.review(reset=5 * HOUR, tool='claude')
        self.assertEqual(self.times(), [0, 5 * HOUR + MIN])
        self.assert_not_skipped(sup)

    def test_a_short_error_waits_also_with_the_rule(self):
        rule()
        sup = self.review(reset=5 * HOUR, pattern='Selected model is at capacity')
        self.assertEqual(self.times(), [0, 5 * HOUR + MIN])
        self.assert_not_skipped(sup)

    def test_a_rule_that_comes_during_the_wait_ends_it_at_once(self):
        sup = self.session_of(5 * HOUR)
        self.run_with_real_sleep(sup, lambda _sup: rule())
        self.assert_skipped(sup)
        self.assertEqual((self.times(), self.second), ([0, 5 * MIN], [True]))

    def test_a_shorter_usage_wait_that_comes_during_the_wait_ends_it_at_once(self):
        sup = self.session_of(5 * HOUR)
        self.run_with_real_sleep(
            sup, lambda _sup: autopilot_fence.limits(self, usage_wait='1h'))
        self.assert_skipped(sup)
        self.assertIn('past usage_wait', sup.state['no_review'])
        self.assertEqual((self.times(), self.second), ([0, 5 * MIN], [True]))

    def test_a_shorter_usage_wait_ends_a_wait_with_an_unknown_reset(self):
        sup = self.session_of(None)
        self.run_with_real_sleep(
            sup, lambda _sup: autopilot_fence.limits(self, usage_wait='1m'))
        self.assert_skipped(sup)
        self.assertIn('past usage_wait', sup.state['no_review'])
        self.assertEqual((self.times(), self.second), ([0, 5 * MIN], [True]))

    def old_reset_check(self):
        """The state of a driver that checks again: its episode still holds a reset that passed."""
        self.disk(None)
        sup = self.usage()
        limit = {'tool': 'codex', 'phase': 'external review', 'since': CLOCK - 5 * MIN,
                 'retries': 2, 'handled_by': 'autopilot', 'next_retry_at': CLOCK + 15 * MIN,
                 'resets_at': CLOCK - HOUR}
        sup.state.update(lost={'usage': CLOCK - 5 * MIN}, limit=limit,
                         restarts=[{'category': 'limit'}])
        return sup

    def test_a_shorter_usage_wait_ends_a_check_that_holds_an_old_reset(self):
        sup = self.old_reset_check()
        self.assertFalse(sup.skip_in_wait())
        autopilot_fence.limits(self, usage_wait='2m')
        self.assertTrue(sup.skip_in_wait())
        self.assertIn('past usage_wait', sup.state['no_review'])

    def test_the_check_at_the_end_of_the_wait_still_runs(self):
        autopilot_fence.limits(self, usage_wait='50m')
        self.disk(None)
        sup = self.usage()
        limit = {'tool': 'codex', 'phase': 'external review', 'since': CLOCK - 50 * MIN,
                 'retries': 1, 'next_retry_at': CLOCK + 1}  # rounded up past the end
        sup.state.update(lost={'usage': CLOCK - 50 * MIN}, limit=limit)
        self.clock = CLOCK + 0.5
        self.assertFalse(sup.skip_in_wait())
        self.assert_not_skipped(sup)

    def test_skip_review_during_the_wait_ends_it_at_once(self):
        def skip(sup):
            common.write_json(sup.sdir / 'inbox' / '1.json',
                              {'skip_external': True, 'by': 'user', 'reason': 'no time'})
        sup = self.session_of(5 * HOUR)
        self.run_with_real_sleep(sup, skip)
        self.assertEqual((sup.state['status'], sup.state['limit'], sup.state['no_review']),
                         ('done', None, 'no time'))
        self.assertEqual((self.times(), self.second), ([0, 5 * MIN], [True]))

    def test_a_rule_that_comes_during_a_claude_wait_leaves_it(self):
        sup = self.session_of(HOUR, tool='claude')
        self.run_with_real_sleep(sup, lambda _sup: rule())
        self.assertEqual(self.times(), [0, HOUR + 5 * MIN])
        self.assert_not_skipped(sup)

    def test_with_no_restart_left_a_short_limit_is_not_late(self):
        sup = self.review(reset=5 * HOUR, max_restarts=0)
        self.assert_failed(sup, 'the restart limit is reached (0)')
        self.assert_not_skipped(sup)

    def test_with_no_restart_left_the_rule_still_ends_the_review(self):
        rule()
        self.assert_restarted_at_once(self.review(reset=5 * HOUR, max_restarts=0))

    def test_a_wait_that_the_rule_ends_uses_no_restart(self):
        self.disk(5 * HOUR)
        sup = self.usage(ends_line(), 'ERROR: boom', ('', 0, lambda _sup: None), max_restarts=1)
        self.run_with_real_sleep(sup, lambda _sup: rule())
        self.assertEqual((sup.state['status'], self.categories(sup)),
                         ('done', ['limit', 'transient']))

    def test_a_wait_that_ended_keeps_its_try_after_a_later_skip(self):
        self.disk(5 * HOUR)
        sup = self.usage(ends_line(), ends_line(first=lambda _sup: rule()),
                         ('', 0, lambda _sup: None))
        sup.run()
        self.assert_skipped(sup)
        self.assertEqual(self.categories(sup), ['limit-reset'])

    def test_a_later_run_after_the_reset_uses_the_reviewer(self):
        self.assert_skipped(self.review(reset=30 * HOUR))
        self.clock, self.attempts = CLOCK + 31 * HOUR, []
        sup = self.usage(('', 0, lambda sup: say(sup, f'--- {REVIEW} ---')), sid=B)
        sup.run()
        self.assertEqual((sup.state['status'], sup.state['phase']), ('done', 'external review'))
        self.assert_not_skipped(sup)


class RestoredReview(ReviewCase):
    """A new supervisor with the wait of a lost one on the limit of the external review."""

    def lost_wait(self, reset, then=rule):
        """The state of a supervisor that a kill stopped in its wait; `then` runs before the kill."""
        self.disk(reset)
        sup = self.usage(ends_line())

        def killed(_delay):
            then()
            raise logincase.Killed()
        sup.sleep_interruptible = killed
        with self.assertRaises(logincase.Killed):
            sup.run()
        self.assert_not_skipped(sup)
        self.attempts = []
        return dict(common.read_json(self.folder(A) / 'state.json'), pid=self.gone.pid)

    def test_the_rule_that_came_during_the_wait_skips_the_review(self):
        sup = self.usage(state=self.lost_wait(5 * HOUR))
        sup.run()
        self.assert_skipped(sup)
        self.assertEqual((self.times(), self.sleeps, self.categories(sup)), ([0], [], ['limit']))

    def test_a_wait_past_a_shorter_usage_wait_skips_the_review_and_does_not_fail(self):
        state = self.lost_wait(5 * HOUR, then=lambda: None)
        autopilot_fence.limits(self, usage_wait='1h')
        sup = self.usage(state=state)
        sup.run()
        self.assert_skipped(sup)
        self.assertIn('past usage_wait', sup.state['no_review'])
        self.assertEqual(self.times(), [0])

    def test_the_rule_skips_the_review_of_a_wait_with_an_unknown_reset(self):
        sup = self.usage(state=self.lost_wait(None))
        sup.run()
        self.assert_skipped(sup)
        self.assertEqual((self.times(), self.sleeps), ([0], []))

    def test_a_reset_that_came_leaves_the_review_to_the_new_runner(self):
        state = self.lost_wait(5 * HOUR)
        self.clock += 6 * HOUR
        sup = self.usage(state=state)
        sup.run()
        self.assertEqual((sup.state['status'], self.times()), ('done', [6 * HOUR]))
        self.assert_not_skipped(sup)

    def test_a_later_refusal_with_no_time_ends_the_old_reset(self):
        self.disk()
        sup = self.usage()
        say(sup, f'--- {REVIEW} ---', self.refusal(self.at(HOUR)))
        waits_line(sup)
        sup.end_waiting_runner()  # the first loss
        self.clock += 2 * HOUR
        waits_line(sup)  # refused again after that reset, with no new time
        sup.save()
        state = dict(common.read_json(sup.sdir / 'state.json'), pid=self.gone.pid)
        autopilot_fence.limits(self, usage_wait='1h')
        sup = self.usage(state=state)
        sup.run()
        self.assert_skipped(sup)
        self.assertIn('past usage_wait', sup.state['no_review'])

    def test_a_refusal_just_after_the_reset_ends_the_old_reset(self):
        self.disk()
        sup = self.usage()
        say(sup, f'--- {REVIEW} ---', self.refusal(self.at(HOUR)))
        waits_line(sup)
        sup.end_waiting_runner()  # the first loss
        self.clock += HOUR + 30  # inside the margin of the reset
        waits_line(sup)
        sup.save()
        state = dict(common.read_json(sup.sdir / 'state.json'), pid=self.gone.pid)
        autopilot_fence.limits(self, usage_wait='1h')
        self.clock += 2 * MIN
        sup = self.usage(state=state)
        sup.run()
        self.assert_skipped(sup)
        self.assertIn('past usage_wait', sup.state['no_review'])

    def test_an_error_line_after_the_reset_ends_the_old_reset_too(self):
        self.disk()
        sup = self.usage()
        say(sup, self.refusal(self.at(HOUR)))
        self.clock += HOUR - 30  # before the reset: it stays
        say(sup, f'error: detected "{USAGE}" in codex output')
        self.assertIn('resets_at', sup.state['limit'])
        self.clock += MIN
        say(sup, f'error: detected "{USAGE}" in codex output')
        self.assertNotIn('resets_at', sup.state['limit'])
        self.assertNotIn('resets', sup.state['limit'])

    def test_a_lost_check_that_holds_an_old_reset_skips_past_a_shorter_usage_wait(self):
        state = self.lost_wait(None, then=lambda: None)
        state['limit']['resets_at'] = CLOCK - HOUR
        autopilot_fence.limits(self, usage_wait='2m')
        self.clock += 5 * MIN
        sup = self.usage(state=state)
        sup.run()
        self.assert_skipped(sup)
        self.assertIn('past usage_wait', sup.state['no_review'])

    def end_a_restored_wait(self, during):
        sup = self.usage(state=self.lost_wait(5 * HOUR, then=lambda: None))
        self.run_with_real_sleep(sup, during)
        self.assertEqual((sup.state['status'], sup.state.get('skip_external'), self.times()),
                         ('done', True, [5 * MIN]))

    def test_a_rule_that_comes_during_a_restored_wait_ends_it_at_once(self):
        self.end_a_restored_wait(lambda _sup: rule())

    def test_skip_review_during_a_restored_wait_ends_it_at_once(self):
        def skip(sup):
            common.write_json(sup.sdir / 'inbox' / '1.json',
                              {'skip_external': True, 'by': 'user', 'reason': 'no time'})
        self.end_a_restored_wait(skip)

    def test_a_shorter_usage_wait_during_a_restored_wait_ends_it_at_once(self):
        self.end_a_restored_wait(lambda _sup: autopilot_fence.limits(self, usage_wait='1h'))

    def test_a_reset_of_the_runner_stays_after_a_lost_supervisor(self):
        self.disk()
        sup = self.usage()
        say(sup, f'--- {REVIEW} ---', self.refusal(self.at(5 * HOUR)))
        waits_line(sup)  # the runner line takes the time
        sup.end_waiting_runner()
        sup.save()
        state = dict(common.read_json(sup.sdir / 'state.json'), pid=self.gone.pid)
        self.assertEqual(state['limit']['resets_at'], CLOCK + 5 * HOUR)
        self.assertEqual(self.watchdog_action(state), watchdog.WAIT)

    def test_a_reset_of_a_driver_wait_stays_after_a_lost_supervisor(self):
        self.disk()
        sup = self.usage(self.limited(reset=5 * HOUR))  # no `error: detected` line

        def killed(_delay):
            raise logincase.Killed()
        sup.sleep_interruptible = killed
        with self.assertRaises(logincase.Killed):
            sup.run()
        state = dict(common.read_json(self.folder(A) / 'state.json'), pid=self.gone.pid)
        self.assertEqual(self.watchdog_action(state), watchdog.WAIT)

    def test_the_watchdog_counts_usage_wait_from_the_first_loss(self):
        state = self.lost_wait(5 * HOUR, then=lambda: None)
        self.assertEqual(self.watchdog_action(state), watchdog.WAIT)
        # the wait of 24h began 20 hours ago, so it ends before the reset
        old = dict(state, lost=dict(state['lost'], usage=CLOCK - 20 * HOUR))
        self.assertEqual(self.watchdog_action(old), watchdog.RESTART)

    def lost_in_place(self, reset):
        """The state of a supervisor that was lost while its runner waited on the limit."""
        self.disk(reset)
        sup = self.usage()
        waits_line(sup)
        sup.end_waiting_runner()  # as the loop of the supervisor: the reset and the first loss
        sup.save()
        return dict(common.read_json(sup.sdir / 'state.json'), pid=self.gone.pid)

    def test_the_rule_skips_the_review_before_the_new_runner_of_a_wait_in_place(self):
        state = self.lost_in_place(5 * HOUR)
        rule()
        runner = []
        sup = self.usage(('', 0, lambda s: runner.append(s.state.get('skip_external'))),
                         state=state)
        sup.run()
        self.assert_skipped(sup)
        self.assertEqual((runner, self.times(), self.sleeps), ([True], [0], []))

    def test_a_wait_in_place_with_no_rule_keeps_the_review(self):
        sup = self.usage(state=self.lost_in_place(5 * HOUR))
        sup.run()
        self.assertEqual(sup.state['status'], 'done')
        self.assert_not_skipped(sup)

    def watchdog_action(self, state):
        """What the watchdog does now with the lost session A of this state."""
        make_flow(steps={'3': {'state': 'running'}})
        meta = common.read_json(self.folder(A) / 'session.json')
        lost = watchdog.Session(A, self.folder(A), meta, state, {})
        with mock.patch.object(watchdog.guard, 'folder_problem', return_value=None):
            return watchdog.decide(lost, {A: lost}, self.clock).action

    def test_the_watchdog_does_not_wait_for_the_reset_of_a_dropped_review(self):
        state = self.lost_wait(5 * HOUR, then=lambda: None)
        self.assertEqual(self.watchdog_action(state), watchdog.WAIT)
        self.assertEqual(self.watchdog_action(dict(state, skip_external=True)), watchdog.RESTART)
        rule()
        self.assertEqual(self.watchdog_action(state), watchdog.RESTART)

    def test_the_watchdog_does_not_wait_past_a_shorter_usage_wait(self):
        state = self.lost_wait(5 * HOUR, then=lambda: None)
        claude = dict(state, limit=dict(state['limit'], tool='claude'))
        self.assertEqual(self.watchdog_action(state), watchdog.WAIT)
        autopilot_fence.limits(self, usage_wait='1h')
        self.assertEqual(self.watchdog_action(state), watchdog.RESTART)
        self.assertEqual(self.watchdog_action(claude), watchdog.RESTART)

    def test_a_wait_in_place_past_a_shorter_usage_wait_skips_the_review(self):
        state = self.lost_in_place(5 * HOUR)
        self.assertEqual(self.watchdog_action(state), watchdog.WAIT)
        autopilot_fence.limits(self, usage_wait='1h')
        self.assertEqual(self.watchdog_action(state), watchdog.RESTART)
        sup = self.usage(state=state)
        sup.run()
        self.assert_skipped(sup)
        self.assertIn('past usage_wait', sup.state['no_review'])


class ReviewGuards(ReviewCase):
    """What gives a limit no reason to skip the review."""

    def test_the_rule_ends_nothing_after_the_review_phase(self):
        rule()
        self.disk(5 * HOUR)
        sup = self.usage()
        say(sup, f'--- {REVIEW} ---')
        waits_line(sup)
        sup.state['phase'] = 'claude review 1'
        with mock.patch.object(sup, 'break_external_review') as break_review:
            sup.end_waiting_runner()
        break_review.assert_not_called()
        self.assert_not_skipped(sup)

    def test_a_quoted_wait_line_ends_no_review(self):
        rule()
        self.disk(5 * HOUR)
        line = f'rate limit detected: "{USAGE}" in codex output, waiting 15m0s before retry...'
        sup = self.usage()
        say(sup, f'--- {REVIEW} ---')
        for quoted in (f'The test prints {line}', f'{line} is the line of the runner'):
            with self.subTest(quoted=quoted):
                say(sup, quoted)
                with mock.patch.object(sup, 'break_external_review') as break_review:
                    sup.end_waiting_runner()
                break_review.assert_not_called()
                self.assert_not_skipped(sup)

    def test_a_quoted_error_line_ends_no_review_after_a_lost_supervisor(self):
        rule()
        self.disk()
        line = f'error: detected "{USAGE}" in codex output'
        sup = self.usage()
        say(sup, f'--- {REVIEW} ---', f'{line} is the line of the runner')
        sup.save()
        state = dict(common.read_json(sup.sdir / 'state.json'), pid=self.gone.pid)
        sup = self.usage(state=state)
        sup.run()
        self.assert_not_skipped(sup)

    def test_a_quoted_reset_time_fails_no_run_after_a_lost_supervisor(self):
        self.disk()
        line = f'error: detected "{USAGE}" in codex output{self.at(30 * HOUR)}'
        sup = self.usage()
        say(sup, f'--- {REVIEW} ---', line)
        sup.save()
        state = dict(common.read_json(sup.sdir / 'state.json'), pid=self.gone.pid)
        sup = self.usage(state=state)
        sup.run()
        self.assertEqual((sup.state['status'], self.times()), ('done', [0]))
        self.assert_not_skipped(sup)

    def test_a_quoted_reset_after_a_wait_counts_for_no_recovery(self):
        self.disk()
        for tool, sid in (('claude', A), ('codex', B)):
            with self.subTest(tool=tool):
                self.attempts = []
                sup = self.usage(sid=sid)
                say(sup, f'--- {REVIEW} ---')
                waits_line(sup, tool=tool)
                say(sup, self.refusal(self.at(30 * HOUR)))  # a quote, after the retry
                sup.save()
                state = dict(common.read_json(sup.sdir / 'state.json'), pid=self.gone.pid)
                sup = self.usage(state=state, sid=sid)
                sup.run()
                self.assertEqual((sup.state['status'], self.times()), ('done', [0]))
                self.assert_not_skipped(sup)

    def test_the_watchdog_waits_for_no_open_reset(self):
        self.disk()
        sup = self.usage()
        waits_line(sup)
        say(sup, self.refusal(self.at(HOUR)))  # no runner line took this time
        limit = sup.state['limit']
        meta = common.read_json(sup.sdir / 'session.json')
        for state, waits in ((limit, False), (dict(limit, reset_open=False), True)):
            lost = watchdog.Session(A, sup.sdir, meta, {'limit': state}, {})
            self.assertEqual(watchdog.limit_end(lost, self.clock) > self.clock, waits)

    def test_an_error_line_that_is_no_limit_opens_no_episode(self):
        sup = self.usage()
        say(sup, f'--- {REVIEW} ---', 'error: detected "bad request" in codex output')
        self.assertIsNone(sup.state.get('limit'))

    def test_the_newest_line_names_the_tool_and_the_pattern(self):
        sup = self.usage()
        waits_line(sup, tool='claude', pattern="You've hit your limit")
        say(sup, f'error: detected "{USAGE}" in codex output')
        self.assertEqual((sup.state['limit']['tool'], sup.state['limit']['pattern']),
                         ('codex', USAGE))

    def test_only_a_run_has_a_reason_and_a_run_with_no_flow_has_no_rule(self):
        rule()
        limit = {'tool': 'codex', 'phase': 'external review', 'pattern': USAGE}
        for sid, meta, late, skips in (
                (A, {'kind': 'plan'}, True, False), (B, {'flow': None}, False, False),
                (B, {'flow': None}, True, True), (B, {}, False, True)):
            with self.subTest(meta=meta, late=late):
                sup = self.usage(sid=sid, **meta)
                self.assertEqual(sup.review_skip_reason(limit, late) is not None, skips)


class NoReviewMark(ReviewCase):
    """Each way a run has no external review sets `no_review`; the first reason stays."""

    LINE = 'external review disabled, skipping...'

    def ran(self, *lines, message=None, fails=False, **meta):
        """A run whose first attempt prints these lines; with `fails`, it then exits with 1."""
        def action(sup):
            say(sup, *lines)
        script = [('', 1, action), ('', 0, lambda _sup: None)] if fails else [('', 0, action)]
        sup = self.usage(*script, **meta)
        if message:
            common.write_json(sup.sdir / 'inbox' / '1.json', message)
        sup.run()
        return sup

    def test_the_line_of_the_runner_marks_a_run_only(self):
        for line, kind, expected in (
                (self.LINE, 'run', 'the runner ran with no external review'),
                (f'the log says "{self.LINE}"', 'run', None),
                (self.LINE, 'plan', None)):
            with self.subTest(line=line, kind=kind):
                self.attempts = []
                sup = self.ran(line, kind=kind)
                self.assertEqual(sup.state.get('no_review'), expected)

    def test_a_failure_of_codex_marks_the_run_and_the_next_runner_keeps_that_reason(self):
        sup = self.ran(f'--- {REVIEW} ---', 'codex: not logged in, please run codex login',
                       fails=True, account=None)
        self.assertEqual(sup.state['status'], 'done')
        say(sup, self.LINE)
        self.assertEqual((sup.state.get('skip_external'), sup.state.get('no_review')),
                         (True, 'codex failed during the external review'))

    def test_skip_review_marks_the_run_unless_the_review_is_over(self):
        skip = {'skip_external': True, 'by': 'user', 'reason': 'no time'}
        for lines, expected in (
                ((), 'no time'),
                ((f'--- {REVIEW} ---',), 'no time'),
                ((f'--- {REVIEW} ---', '--- claude review 1: critical ---'), None)):
            with self.subTest(lines=lines):
                self.attempts = []
                sup = self.usage(('', 0, lambda _sup: None))
                say(sup, *lines)
                common.write_json(sup.sdir / 'inbox' / '1.json', skip)
                with mock.patch.object(sup, 'break_external_review'):
                    sup.process_inbox()
                self.assertEqual((sup.state.get('skip_external'), sup.state.get('no_review')),
                                 (True, expected))

    def test_a_runner_that_starts_after_the_review_marks_nothing(self):
        sup = self.ran(f'--- {REVIEW} ---', '--- claude review 1: critical ---', self.LINE)
        self.assertNotIn('no_review', sup.state)

    def test_skip_review_in_a_later_review_phase_marks_the_run(self):
        sup = self.usage()
        say(sup, f'--- {REVIEW} ---', '--- claude review 1: critical ---', f'--- {REVIEW} ---')
        common.write_json(sup.sdir / 'inbox' / '1.json',
                          {'skip_external': True, 'by': 'user', 'reason': 'no time'})
        with mock.patch.object(sup, 'break_external_review'):
            sup.process_inbox()
        self.assertEqual(sup.state.get('no_review'), 'no time')

    def test_a_new_supervisor_keeps_that_the_review_is_over(self):
        sup = self.usage(('', 0, lambda sup: say(sup, self.LINE)), state=dict(
            status='running', pid=self.gone.pid, attempt=1, restarts=[], seq=0,
            external_over=True))
        sup.run()
        self.assertNotIn('no_review', sup.state)

    def test_a_new_supervisor_keeps_the_mark(self):
        sup = self.usage(state=dict(status='running', pid=self.gone.pid, attempt=1, restarts=[],
                                    seq=0, no_review='no time'))
        self.assertEqual(sup.state.get('no_review'), 'no time')


class Usage(UsageCase):
    """A runner that exits on a usage limit."""

    def test_the_run_goes_on_at_the_reset_and_uses_one_try(self):
        sup = self.usage(self.limited(10 * HOUR))
        sup.run()
        self.assertEqual((sup.state['status'], self.times()), ('done', [0, 10 * HOUR + MIN]))
        self.assertEqual(self.categories(sup), ['limit-reset'])
        self.assertEqual(notes(), [])

    def test_a_reset_after_the_end_of_the_wait_fails_at_once(self):
        sup = self.usage(self.limited(25 * HOUR))
        sup.run()
        self.assertEqual((self.times(), self.sleeps, self.categories(sup)), ([0], [], []))
        note = self.assert_failed(sup, 'after the end of the wait (24h)')
        day = limits.time.strftime('%Y-%m-%d %H:%M', limits.time.localtime(CLOCK + 25 * HOUR))
        self.assertIn(day, note['what'])
        self.assertIn(day, note['action'])
        self.assertEqual(self.event(sup, 'failed')['resets_in_s'], 25 * HOUR)

    def test_the_end_counts_from_the_first_loss(self):
        autopilot_fence.limits(self, usage_wait='12h')
        sup = self.usage(self.limited(), self.limited(12 * HOUR - 10 * MIN))
        sup.run()
        self.assertEqual(self.times(), [0, 15 * MIN])
        self.assertEqual(self.assert_failed(sup, 'after the end of the wait (12h)')['tries'],
                         [CLOCK])

    def test_an_unknown_reset_gets_a_check_each_15_minutes_until_the_end(self):
        autopilot_fence.limits(self, usage_wait='50m')
        sup = self.usage(*[self.limited()] * 9, max_restarts=0)
        sup.run()
        # the last check is at the end
        self.assertEqual(self.times(), [n * MIN for n in (0, 15, 30, 45, 50)])
        self.assertEqual(self.categories(sup), ['limit'] * 4)
        self.assert_failed(sup, 'no reset of the usage limit for 50m')

    def test_a_limit_at_the_second_section_of_each_attempt_still_ends(self):
        autopilot_fence.limits(self, usage_wait='50m')
        sup = self.usage(*[self.limited(first=section(2))] * 9, max_restarts=0)
        sup.run()
        self.assertEqual(self.times(), [n * MIN for n in (0, 15, 30, 45, 50)])
        self.assert_failed(sup, 'no reset of the usage limit for 50m')

    def test_only_a_known_reset_uses_a_try(self):
        sup = self.usage(self.limited(), self.limited(HOUR), self.limited(), self.limited(HOUR),
                         max_restarts=1)
        sup.run()
        self.assertEqual(self.categories(sup), ['limit', 'limit-reset', 'limit'])
        self.assert_failed(sup, 'the restart limit is reached (1)')

    def test_a_try_at_a_reset_counts_for_the_other_failures_too(self):
        def works(sup):
            for _ in range(4):  # the first three can be the rest of a wrapped limit line
                sup.scan_line('Write the parser')
        sup = self.usage(self.limited(HOUR), (KILLED, 1, works), max_restarts=1)
        sup.run()
        self.assertEqual(self.event(sup, 'failed')['reason'], 'restart limit reached (1)')

    def test_a_reset_that_passed_is_not_known(self):
        sup = self.usage(self.limited(HOUR), self.limited(-MIN), max_restarts=1)
        sup.run()
        self.assertEqual(sup.state['status'], 'done')
        self.assertEqual(self.times(), [0, 61 * MIN, 76 * MIN])

    def test_a_text_reset_takes_the_time_of_the_disk_record(self):
        for hours, status, times in ((5, 'done', [0, 5 * HOUR + MIN]), (30, 'failed', [0])):
            with self.subTest(hours=hours):
                self.clock, self.attempts = CLOCK, []
                self.on_disk(hours * HOUR)
                sup = self.usage(self.limited(text=' · resets 3pm (Europe/London)'))
                sup.run()
                self.assertEqual((sup.state['status'], self.times()), (status, times))
        self.assertEqual(sup.state['limit']['resets_at'], CLOCK + 30 * HOUR)
        self.assert_failed(sup, 'after the end of the wait (24h)')

    def test_a_text_reset_with_no_record_gets_the_checks(self):
        sup = self.usage(*[self.limited(text=' · resets 3pm (Europe/London)')] * 2)
        sup.run()
        self.assertEqual((sup.state['status'], self.times()), ('done', [0, 15 * MIN, 30 * MIN]))
        self.assertEqual(self.categories(sup), ['limit'] * 2)

    def test_a_failed_check_keeps_the_time_and_a_prompt_of_a_plan_session_gives_a_new_one(self):
        autopilot_fence.limits(self, usage_wait='2h')
        seen = []

        def starts(then=None):
            def action(sup):
                sup.event('started', attempt=sup.state['attempt'])
                sections(sup, 1)
                seen.append(dict(sup.state.get('lost') or {}))
                if then:
                    then(sup)
            return action

        def much_later(sup):
            ask(sup)
            self.clock += 3 * HOUR
        sup = self.usage(self.limited(), self.limited(first=starts()),
                         self.limited(first=starts(much_later)), self.limited(first=starts()),
                         *[self.limited()] * 9, kind='plan')
        sup.run()
        first, same, new = (found['usage'] for found in seen)
        self.assertEqual((first, same), (CLOCK, CLOCK))
        self.assertEqual(new, CLOCK + 3 * HOUR + 30 * MIN)
        self.assertEqual(self.clock, new + 2 * HOUR)
        self.assertEqual(self.assert_failed(sup, 'for 2h')['tries'], [new])


class RestoredWait(UsageCase):
    """A new supervisor with the retry time of a lost one."""

    def test_the_retry_time_is_not_past_the_end_of_the_wait(self):
        autopilot_fence.limits(self, usage_wait='50m')
        since = CLOCK - 45 * MIN
        sup = self.usage(state={
            'status': 'restarting', 'pid': self.gone.pid, 'seq': 4, 'last_seq': 4, 'events': [],
            'attempt': 1, 'restarts': [], 'lost': {'usage': since},
            'limit': {'since': since, 'retries': 1, 'tool': 'claude', 'account': self.account,
                      'handled_by': 'autopilot', 'next_retry_at': CLOCK + 15 * MIN}})
        sup.run()
        self.assertEqual((sup.state['status'], self.times()), ('done', [6 * MIN]))

    def test_a_reset_that_the_disk_gives_at_restore_counts_at_the_next_refusal(self):
        sup = self.usage(self.limited(), state={
            'status': 'restarting', 'pid': self.gone.pid, 'seq': 4, 'last_seq': 4, 'events': [],
            'attempt': 1, 'restarts': [], 'lost': {'usage': CLOCK - 10 * MIN},
            'limit': {'since': CLOCK - 10 * MIN, 'retries': 1, 'tool': 'claude',
                      'account': self.account, 'handled_by': 'autopilot',
                      'next_retry_at': CLOCK + 5 * MIN}})
        self.on_disk(30 * MIN)
        sup.run()
        # the check of the lost supervisor keeps its time; its refusal waits for the reset
        self.assertEqual((sup.state['status'], self.times()), ('done', [5 * MIN, 31 * MIN]))
        self.assertEqual(self.categories(sup), ['limit-reset'])

    def test_the_look_at_restore_leaves_the_disk_look_of_the_next_refusal(self):
        refused = self.limited(first=lambda sup: self.on_disk(72 * HOUR))
        sup = self.usage(refused, state={
            'status': 'restarting', 'pid': self.gone.pid, 'seq': 4, 'last_seq': 4, 'events': [],
            'attempt': 1, 'restarts': [], 'lost': {'usage': CLOCK - 10 * MIN},
            'limit': {'since': CLOCK - 10 * MIN, 'retries': 1, 'tool': 'claude',
                      'account': self.account, 'handled_by': 'autopilot',
                      'next_retry_at': CLOCK + 5 * MIN}})
        self.on_disk(2 * MIN)
        sup.run()
        self.assertEqual(self.times(), [5 * MIN])
        self.assert_failed(sup, 'after the end of the wait (24h)')

    def test_a_known_reset_after_the_end_of_the_wait_fails_with_no_start(self):
        self.assert_late_wait_fails('autopilot')

    def test_a_late_wait_of_the_runner_fails_with_no_start(self):
        self.assert_late_wait_fails('ralphex')

    def test_a_late_limit_with_no_wait_on_record_fails_with_no_start(self):
        # the supervisor was lost after it saved the reset and before it started its wait
        self.assert_late_wait_fails(None)

    def assert_late_wait_fails(self, handled_by):
        autopilot_fence.limits(self, usage_wait='50m')
        since = CLOCK - 45 * MIN
        sup = self.usage(state={
            'status': 'restarting', 'pid': self.gone.pid, 'seq': 4, 'last_seq': 4, 'events': [],
            'attempt': 1, 'restarts': [], 'lost': {'usage': since},
            'limit': {'since': since, 'retries': 1, 'tool': 'claude', 'account': self.account,
                      'handled_by': handled_by, 'next_retry_at': CLOCK + 2 * HOUR,
                      'resets_at': CLOCK + 2 * HOUR}})
        sup.run()
        self.assertEqual(self.times(), [])
        self.assert_failed(sup, 'after the end of the wait (50m)')


class RestoredInPlace(UsageCase):
    """A new supervisor with the limit of a runner that waited in place."""

    def test_the_new_runner_is_stopped_only_after_its_own_refusal(self):
        sup = self.usage(state={
            'status': 'running', 'pid': self.gone.pid, 'seq': 4, 'last_seq': 4, 'events': [],
            'attempt': 1, 'restarts': [], 'lost': {'usage': CLOCK - 25 * HOUR},
            'limit': {'since': CLOCK - 25 * HOUR, 'retries': 1, 'tool': 'claude',
                      'handled_by': 'ralphex', 'next_retry_at': CLOCK + 15 * MIN}})
        with mock.patch.object(sup, 'kill_child') as kill:
            sup.end_waiting_runner()  # it has not come to the limit: the quota can be free
            kill.assert_not_called()
            sup.scan_line('rate limit detected: "You\'ve hit your limit" in claude output, '
                          'waiting 15m0s before retry...')
            sup.end_waiting_runner()
            kill.assert_called_once_with()


class InPlace(UsageCase):
    """A runner that waits on the limit itself: it tries again each 15 minutes."""

    def test_a_reset_inside_the_wait_leaves_the_runner_alone(self):
        sup = self.run_it(reset=5 * HOUR, free=5 * HOUR)
        self.assertEqual((sup.state['status'], self.stops), ('done', []))
        self.assertEqual(self.kinds(sup).count('limit-cleared'), 1)

    def test_a_pause_stops_a_runner_that_waits_on_a_limit_at_once(self):
        sup = self.run_it(reset=5 * HOUR, free=5 * HOUR, message={
            'stop_after_task': True, 'pause': True, 'by': 'autopilot', 'reason': 'flow pause'})
        self.assertEqual((sup.state['status'], sup.state.get('paused'), len(self.tries)),
                         ('stopped', True, 1))
        self.assertEqual(self.stops, [0])

    def test_a_reset_after_the_end_stops_the_runner_at_once(self):
        sup = self.run_it(reset=25 * HOUR)
        self.assertEqual((len(self.stops), len(self.tries)), (1, 1))
        self.assertLess(self.stops[0], 5 * MIN)
        self.assert_failed(sup, 'after the end of the wait (24h)')
        self.assertNotIn('limit-cleared', self.kinds(sup))

    def test_a_text_reset_takes_the_time_of_the_disk_record(self):
        self.on_disk(30 * HOUR)
        sup = self.run_it()
        self.assertEqual(len(self.tries), 1)
        self.assert_failed(sup, 'after the end of the wait (24h)')

    def test_an_unknown_reset_stops_the_runner_at_the_end(self):
        autopilot_fence.limits(self, usage_wait='50m')
        with mock.patch.object(limits.wakeplan, 'disk_reset', return_value=None) as disk:
            sup = self.run_it()
        self.assertEqual(self.stops, [50 * MIN])
        self.assertEqual(disk.call_count, len(self.tries))  # one look for each refusal
        self.assert_failed(sup, 'no reset of the usage limit for 50m')

    def test_a_late_try_of_the_runner_decides_first(self):
        # the machine sleeps past the end: the next try of the runner works
        sup = self.run_it(free=25 * HOUR, sleeps={5 * MIN: 25 * HOUR})
        self.assertEqual((sup.state['status'], self.stops), ('done', []))
        self.assertEqual(len(self.tries), 2)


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

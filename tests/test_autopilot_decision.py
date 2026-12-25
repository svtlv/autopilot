"""A session of kind `decide`: a decision model (Story 10). Unit tests with no supervisor process.

The launch is patched (`sessions.launch_supervisor`), the session folders are written by hand,
and the tests of the supervisor mixin build the `Supervisor` object over such a folder and run
it in this process. The child of a mixin test is a short Python script. The cases that start a
real supervisor, and the kill cases, are in test_autopilot_decision_kill.py.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
import autopilot_route  # noqa: E402
from autopilot_driver import (  # noqa: E402
    cihost, ciwait, cli, common, conductrec, control, decide, decideask, decidebrief, decidebudget,
    decidecheck,
    decidecommand, decidejob, decidelaunch, decidelegacy, decidetries, epicstory, flows, guard, journal,
    questions, retry, sessionlaunch, sessions, simplestory, supervisor, uncommitted, watchdog)
import autopilot_epicgit  # noqa: E402
import legacy_state  # noqa: E402
import test_autopilot_guard as guards  # noqa: E402  (a module import: its tests do not run twice)
from test_autopilot_flowwatch import FlowState, dead_pid  # noqa: E402

DID = 'd1'
STARTS = 1 + retry.SHIPPED['decision']['retries']  # the starts of one decision by default
STORY_STARTS = retry.DEFAULTS[retry.STORY_STARTS]
FIELDS = {'decision': DID, 'story': '2', 'timeout_s': 60}


def command(program=sys.executable, *rest):
    """The command that decide.start gives in extra['command']."""
    argv = [program, '-p', 'Read the decision job file /x/job.md and do exactly what it says.',
            '--add-dir', '/x', *rest]
    return {'argv': argv, 'cli_args': ['--dangerously-skip-permissions'], 'executor': 'claude',
            'runner_command': 'claude', 'policy': {'runtime': 300}}


class FakeJob:
    """The job handle that a patched `launch_supervisor` returns."""
    pid, method = 4242, 'popen'


def refuse(name):
    """A patch that fails the test when the code calls it."""
    return mock.Mock(side_effect=AssertionError(f'{name} must not run for a decide session'))


class Rules(unittest.TestCase):
    """The pure rules of decidelaunch."""

    def test_a_start_with_no_argv_is_an_error(self):
        for bad in ({}, {'argv': []}, {'argv': ['', '-p']}, {'argv': 'claude -p'}):
            with self.subTest(command=bad), contextlib.redirect_stdout(io.StringIO()), \
                    self.assertRaises(SystemExit):
                decidelaunch.command('decide', {'command': bad}, [])
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            decidelaunch.command('decide', {}, [])  # no command and no restore_from


class DecideCase(FlowState):
    """A flow in a committed repository, and the session folders of decision models."""

    def setUp(self):
        super().setUp()
        self.flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)

    def folder(self, sid):
        return self.state / 'sessions' / sid

    def meta(self, sid):
        return common.read_json(self.folder(sid) / 'session.json')

    def decide_session(self, sid, status='running', pid=None, **meta):
        """A decide session of the flow, written by hand (dead pid: lost)."""
        fields = {'kind': 'decide', 'target': DID, 'wake': 'off', **command(), **FIELDS, **meta}
        return self.make_session(self.flow, sid, status=status,
                                 pid=dead_pid() if pid is None else pid, **fields)

    def start(self, extra, **patches):
        """start_session of kind decide with the launch patched; the session.json it wrote."""
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(sessions, 'launch_supervisor',
                                                  return_value=FakeJob()))
            for name in ('require_tools', 'new_command', 'resumed_command', 'runner_of',
                         'ensure_safety_rules', 'runner_has_plan_review'):
                stack.enter_context(mock.patch.object(sessions, name, refuse(name)))
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(sessions, name, value))
            result = sessions.start_session('decide', DID, [], 0, self.flow, extra=extra,
                                            report=False)
        return result, self.meta(result['session'])


class Resume(DecideCase):
    """AP resume of a decide session (control.resume_session)."""

    OLD = '20261209-100000-decide-0001'

    def resume(self, **meta):
        self.decide_session(self.OLD, executor='claude', runner_command='claude-x', **meta)
        guard_patches = (
            mock.patch.object(sessions, 'launch_supervisor', return_value=FakeJob()),
            mock.patch.object(sessions, 'runner_of', refuse('runner_of')),
            mock.patch.object(sessions, 'require_tools', refuse('require_tools')),
            mock.patch.object(uncommitted, 'resume_lost', refuse('resume_lost')),
            mock.patch.object(control, 'record_session', refuse('record_session')))
        with contextlib.ExitStack() as stack:
            for patch in guard_patches:
                stack.enter_context(patch)
            result = control.resume_session(self.folder(self.OLD), self.meta(self.OLD))
        return result, self.meta(result['session'])


    def test_a_resume_of_a_half_started_session_finishes_the_resume_of_its_source(self):
        new = '20261209-100001-decide-0002'
        self.decide_session(self.OLD, executor='claude', runner_command='claude-x')
        self.decide_session(new, executor='claude', runner_command='claude-x',
                            restore_from=self.OLD)
        common.write_json(self.folder(new) / 'state.json', {'status': 'starting'})
        folder = journal.ops_dir(sdir=self.folder(self.OLD))
        with journal.op_lock(folder, 'resume'):
            journal.begin(folder, 'resume', params={'session': self.OLD},
                          steps=control.RESUME_STEPS, data={'session': new, 'account': None})
        with mock.patch.object(sessions, 'launch_supervisor', return_value=FakeJob()) as start:
            result = control.resume_session(self.folder(new), self.meta(new))
        self.assertEqual((result['session'], start.call_count), (new, 1))
        self.assertFalse((folder / 'resume.json').exists())  # nothing is left to the watchdog
        self.assertEqual(guard.newest(self.OLD), new)  # no third session


class Watchdog(guards.GuardCase):
    """watchdog.decide and watchdog.resume of a lost decide session."""

    def decide_session(self, sid=guards.OLD, **meta):
        return self.session(sid, kind='decide', target=DID, argv=command()['argv'], wake='off',
                            **meta)

    def test_the_resume_still_checks_the_login(self):
        self.decide_session(login_vars=['NO_SUCH_LOGIN_VARIABLE'])
        everyone = watchdog.load_sessions()
        with mock.patch.object(watchdog, 'resume_child', refuse('resume_child')):
            found = watchdog.resume(everyone[guards.OLD], guards.T)
        self.assertEqual(found.action, watchdog.REFUSED)
        self.assertIn('NO_SUCH_LOGIN_VARIABLE', found.reason)


class Mixin(guards.GuardCase):
    """run_decide: one attempt, its end status and its two events, with a fake child."""

    def ends(self, sup):
        return [(e['kind'], e.get('status'), e.get('error')) for e in sup.state['events']]

    def test_a_program_that_cannot_start_is_failed(self):
        sdir = self.session(guards.OLD, st={'status': 'starting', 'seq': 0, 'events': []},
                            kind='decide', target=DID, flow=None, wake='off',
                            argv=[str(self.dir / 'no-such-model')], policy={})
        sup = supervisor.Supervisor(sdir)
        self.addCleanup(sup.log.close)
        sup.run()
        self.assertEqual(self.ends(sup), [('decision-end', 'failed', 'start failed')])


TEXT = 'EVENT-TEXT-4711: the runner asks which store to use'
SECRET_TEXT = 'the runner printed: claude --api-key sk-live-0123456789abcdef'


class FakeLaunch:
    """A patched `sessions.launch_reserved`: it records each call with the current folder and
    writes the session folder of a live decision model by hand (no supervisor)."""

    def __init__(self, case):
        self.case, self.calls, self.fail = case, [], []

    def __call__(self, sid, kind, target, cli_args, max_restarts, flow=None, extra=None,
                 prompt=None):
        self.calls.append({'sid': sid, 'kind': kind, 'target': target, 'cli_args': cli_args,
                           'max_restarts': max_restarts, 'flow': flow, 'extra': extra,
                           'cwd': os.getcwd()})
        if self.fail:
            failure = self.fail.pop(0)
            raise failure() if callable(failure) else failure
        fields = {k: v for k, v in extra.items() if k != 'command'}
        shutil.rmtree(self.case.folder(sid), ignore_errors=True)  # as launch_session does
        self.case.make_session(flow, sid, kind=kind, target=target, created=common.now(),
                               **extra['command'], **fields)
        return {'session': sid}


def died(message):
    """A failure of the launch as common.die makes it: it prints the error line, then exits."""
    def failure():
        print(json.dumps({'error': message}))
        return SystemExit(1)
    return failure


class DecisionCase(DecideCase):
    """decide.start and decide.advance with the launch patched and the model faked by hand."""

    def setUp(self):
        super().setUp()
        autopilot_route.no_router(self)  # no real agrouter, no line: the route is `rule`
        autopilot_fence.limits(self, decision_retry_delay='0s')  # a retry starts at once
        self.launch = FakeLaunch(self)
        self.programs = {'claude': '/opt/fake/bin/claude', 'codex': '/opt/fake/bin/codex'}
        for target, name, value in (
                (sessions, 'launch_reserved', self.launch),
                (decidecommand, 'find_program', lambda name, repo: self.programs.get(name))):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def begin(self, event='plan-prompt', subject=None, text=TEXT, **kw):
        subject = {'session': 'no-such-session', 'prompt': 'p1'} if subject is None else subject
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            return decide.start(self.flow, event, text, subject, **kw)

    def advance(self, rec):
        with contextlib.redirect_stdout(io.StringIO()):
            return decide.advance(rec['ref'])

    def end(self, rec, status='done', result=None):
        """The session of the newest start ends with status; result is a dict, raw text or
        None (no result.json)."""
        sdir = self.folder(rec['session'])
        st = common.read_json(sdir / 'state.json')
        common.write_json(sdir / 'state.json', dict(st, status=status))
        if result is not None:
            raw = json.dumps(result) if isinstance(result, dict) else result
            decide.result_file(self.flow, rec['id']).write_text(raw, encoding='utf-8')

    def config(self, text):
        (self.repo / '.ralphex' / 'config').write_text(text, encoding='utf-8')

    def driver_questions(self):
        return [q for q in flows.flow_questions(self.flow) if q.get('from') == decide.DRIVER]

    def flow_log(self, by):
        return [e for e in common.read_jsonl(common.flow_dir(self.flow) / 'decisions.jsonl')
                if e.get('by') == by]

    def assert_gave_up(self, rec, problem, asked=True):
        self.assertEqual((rec['state'], rec['outcome'], rec['problem']),
                         ('settled', 'gave-up', problem))
        found = self.driver_questions()
        self.assertEqual(len(found), 1 if asked else 0)
        self.assertEqual(rec['driver_question'], found[0]['qid'] if asked else None)
        return found[0] if asked else None


class Start(DecisionCase):
    """decide.start: the job, the command, the folder and the launch."""

    def test_a_job_with_a_secret_starts_no_model(self):
        rec = self.begin(text=SECRET_TEXT)
        self.assertEqual(self.launch.calls, [])
        self.assertFalse(Path(rec['job']).exists())
        self.assertEqual([(s['session'], s['problem']) for s in rec['starts']],
                         [(None, 'secret')])
        question = self.assert_gave_up(rec, 'secret')
        stored = json.dumps([rec, question, common.read_jsonl(
            common.flow_dir(self.flow) / 'decisions.jsonl')])
        self.assertNotIn('sk-live', stored)

    def test_a_known_secret_in_the_event_text_starts_no_model(self):
        self.config('notify_webhook_urls = https://ntfy.sh/topic-s3cret-x\n')
        for where in ('text', 'subject'):
            with self.subTest(where=where):
                rec = self.begin(text='see topic-s3cret-x' if where == 'text' else TEXT,
                                 subject={'session': 'topic-s3cret-x', 'prompt': 'p1'}
                                 if where == 'subject' else None)
                self.assertFalse(Path(rec['job']).exists())
                self.assertEqual(rec['problem'], 'secret')
        self.assertEqual(self.launch.calls, [])

    def test_a_secret_in_a_finding_starts_no_model(self):
        """The line of a finding in the job starts with its id, so the driver also reads the bare
        text: a key at its start is a secret line."""
        self.config('notify_webhook_urls = https://ntfy.sh/topic-s3cret-x\n')
        for text in ('api_key = sk-live-0123456789abcdef', 'Task 1 - it posts to topic-s3cret-x'):
            with self.subTest(text=text):
                rec = self.begin('review-choice', findings=[
                    {'n': 1, 'severity': 'MAJOR', 'text': text}])
                self.assertFalse(Path(rec['job']).exists())
                self.assertEqual(rec['problem'], 'secret')
        self.assertEqual(self.launch.calls, [])


class Folder(DecisionCase):
    """decide.folder_of: the subject session, the story worktree, the flow repository."""

    def test_a_failed_launch_counts_as_a_start_and_the_folder_comes_back(self):
        before = os.getcwd()
        self.launch.fail.append(died('the supervisor exited before it started the runner'))
        rec = self.begin()
        self.assertEqual(os.getcwd(), before)
        self.assertEqual([s['problem'] for s in rec['starts']], ['launch', None])
        self.assertEqual(rec['starts'][0]['detail'],
                         'the supervisor exited before it started the runner')
        self.assertEqual([c['sid'] for c in self.launch.calls],
                         [s['session'] for s in rec['starts']])
        self.assertEqual(rec['state'], 'running')


class Advance(DecisionCase):
    """decide.advance: the result, the retry and the driver question."""

    def open_questions(self):
        return [q['qid'] for q in flows.flow_questions(self.flow) if flows.unanswered(q)]

    def test_a_summary_with_a_secret_is_not_kept(self):
        rec = self.begin()
        self.end(rec, result={'outcome': 'gave-up',
                              'summary': 'it needs --api-key sk-live-0123456789abcdef'})
        rec = self.advance(rec)
        self.assertNotIn('sk-live', json.dumps([rec, common.read_jsonl(
            common.flow_dir(self.flow) / 'decisions.jsonl')]))

    @unittest.skipIf(sys.platform == 'win32', 'a link needs rights on Windows')
    def test_a_result_that_is_a_link_is_not_followed(self):
        rec = self.begin()
        target = self.state / 'elsewhere.json'
        target.write_text(json.dumps({'outcome': 'answered', 'summary': 'done'}),
                          encoding='utf-8')
        decide.result_file(self.flow, rec['id']).symlink_to(target)
        self.end(rec)
        rec = self.advance(rec)
        self.assertEqual(rec['starts'][0]['problem'], 'unreadable')


class StoryBudget(DecisionCase):
    """The decision starts are counted for each story (`decidebudget.story_starts`)."""

    SESSION = '20261216-100000-run-0001'

    def spend(self, count, story=None, session=None, old=False):
        """A settled decision of the story with count failed starts. old: a record of the old form,
        with no `story` key."""
        subject = {'session': session or 'no-such-session', 'prompt': 'p0'}
        rec = decide.new_record(self.flow, 'plan-prompt',
                                dict(subject, **({'story': story} if story else {})), 60)
        if old:
            del rec['story']
        start = {'session': None, 'time': 1, 'end': 1, 'problem': 'no-result'}
        decide.save(dict(rec, starts=[dict(start) for _ in range(count)], state='settled',
                         outcome='gave-up'))

    def subject(self, story=None):
        return dict({'session': 'no-such-session', 'prompt': 'p1'}, **(
            {'story': story} if story else {}))

    def test_a_story_that_spent_its_starts_settles_budget_and_another_story_starts(self):
        self.spend(STORY_STARTS, story='2')
        rec = self.begin(subject=self.subject('2'))
        self.assertEqual((self.launch.calls, rec['starts']), ([], []))
        self.assert_gave_up(rec, 'budget')
        self.begin(subject=self.subject('3'))
        self.assertEqual(len(self.launch.calls), 1)

    def test_the_last_start_of_a_story_gets_no_retry(self):
        self.spend(STORY_STARTS - 1, story='2')
        rec = self.begin(subject=self.subject('2'))
        self.assertEqual(len(self.launch.calls), 1)
        self.end(rec)
        self.assert_gave_up(self.advance(rec), 'budget')
        self.assertEqual(len(self.launch.calls), 1)

    def test_the_starts_of_a_grant_run_with_no_start_left_and_do_not_count(self):
        self.spend(STORY_STARTS, story='2')
        grant = {'question': 'q5', 'by': 'user', 'starts': 2}
        self.assertFalse(decidebudget.grant_used(self.flow, 'q5'))
        rec = self.begin(subject=self.subject('2'), grant=grant)
        self.assertEqual((rec['grant'], len(self.launch.calls)), (grant, 1))
        self.end(rec)
        self.assertEqual(len(self.advance(rec)['starts']), 2)  # its retry is in the grant too
        self.assertEqual(decidebudget.story_starts(self.flow, '2'), STORY_STARTS)
        self.assertTrue(decidebudget.grant_used(self.flow, 'q5'))
        self.assertFalse(decidebudget.starts_left(self.flow, '2'))
        self.assertIsNone(self.begin(subject=self.subject('3'))['grant'])  # a usual decision

    def test_the_decisions_of_no_story_count_apart(self):
        self.spend(STORY_STARTS)  # the design stage and the flow: no story
        self.assertEqual([decidebudget.story_starts(self.flow, story)
                          for story in (None, '2', simplestory.SIMPLE_ID)],
                         [STORY_STARTS, 0, 0])
        self.assertFalse(decidebudget.starts_left(self.flow, None))
        self.assertTrue(decidebudget.starts_left(self.flow, '2'))
        self.assert_gave_up(self.begin(), 'budget')
        self.begin(subject=self.subject('2'))
        self.assertEqual(len(self.launch.calls), 1)

    def test_an_old_record_with_no_story_counts_for_the_story_of_its_session(self):
        self.make_session(self.flow, self.SESSION, step='2')
        self.spend(5, session=self.SESSION, old=True)
        self.spend(3, story='2')
        self.assertEqual([decidebudget.story_starts(self.flow, story) for story in (None, '2', '3')],
                         [0, 8, 0])
        rec = decide.read_record(self.flow, 'd1')
        self.assertNotIn('story', rec)
        self.assertEqual(decidebudget.story_of(rec, flows.load_flow(self.flow)), '2')

    def test_in_a_simple_flow_a_session_with_no_step_is_the_virtual_story(self):
        self.make_session(self.flow, self.SESSION)
        self.spend(4, session=self.SESSION, old=True)
        simple = simplestory.SIMPLE_ID
        self.assertEqual([decidebudget.story_starts(self.flow, story) for story in (None, simple)],
                         [0, 4])
        rec = decide.read_record(self.flow, 'd1')
        self.assertIsNone(decidebudget.story_of(rec, {'kind': 'epic'}))  # an epic has no such story
        other = dict(rec, flow='other-flow')  # a session of another flow counts for no story
        self.assertIsNone(decidebudget.story_of(other, flows.load_flow(self.flow)))

    def test_the_count_loads_the_flow_once(self):
        self.make_session(self.flow, self.SESSION, step='2')
        for _ in range(4):
            self.spend(1, session=self.SESSION, old=True)
        with mock.patch.object(flows, 'load_flow', wraps=flows.load_flow) as load:
            self.assertEqual(decidebudget.story_starts(self.flow, '2'), 4)
        self.assertEqual(load.call_count, 1)

    def test_a_review_choice_with_no_start_left_gets_no_driver_question(self):
        self.spend(STORY_STARTS, story='2')
        self.assert_gave_up(self.begin('review-choice', subject=self.subject('2')), 'budget',
                            asked=False)  # the conductor answers that prompt itself
        self.assert_gave_up(self.begin('plan-prompt', subject=self.subject('2')), 'budget')

    def test_a_review_choice_with_starts_left_keeps_its_driver_question(self):
        rec = self.begin('review-choice', subject=self.subject('2'))
        self.end(rec, result={'outcome': 'gave-up', 'summary': 'no answer'})
        rec = self.advance(rec)
        self.end(rec, result={'outcome': 'gave-up', 'summary': 'no answer'})
        self.assert_gave_up(self.advance(rec), 'gave-up')

    def test_the_story_of_a_session_and_its_starts(self):
        other = '20261216-100000-run-0002'
        self.make_session(self.flow, self.SESSION, step='2')
        self.make_session(self.flow, other, step='3')
        self.spend(STORY_STARTS, story='2')
        info = flows.load_flow(self.flow)
        self.assertEqual([decidebudget.session_story(self.flow, sid, info)
                          for sid in (self.SESSION, other, 'no-such-session')], ['2', '3', None])
        self.assertEqual([decidebudget.session_has_start(self.flow, sid)
                          for sid in (self.SESSION, other)], [False, True])
        self.assertIsNone(decidebudget.session_story('other-flow', self.SESSION, info))

    def test_the_retry_limit_of_an_event_is_still_two(self):
        self.assertEqual(STARTS, 2)
        rec = self.begin(subject=self.subject('2'))
        self.end(rec)
        rec = self.advance(rec)
        self.assertEqual((rec['state'], len(rec['starts'])), ('running', 2))
        self.end(rec)
        rec = self.advance(rec)
        self.assert_gave_up(rec, 'no-result')
        self.assertEqual(len(self.launch.calls), 2)


class Limits(DecisionCase):
    """The limits of `[limits]` of one decision, and its `decision` problem."""

    def limits(self, **values):
        autopilot_fence.limits(self, **dict({'decision_retry_delay': '0s'}, **values))

    def times(self, rec):
        """The time limit of each start in its record and in the last launch."""
        return ([s.get('timeout_s') for s in rec['starts']],
                self.launch.calls[-1]['extra']['timeout_s'])

    def fail_start(self, rec):
        """The newest start ends with no result; the decision after one advance."""
        self.end(rec)
        return self.advance(rec)

    def found(self):
        return {pid: (note['state'], note['number'], note['count'], note['what'])
                for pid, note in retry.problems(self.flow).items()}

    def notes(self):
        return [e['problem'] for e in common.read_jsonl(
            common.flow_dir(self.flow) / 'decisions.jsonl') if 'problem' in e]

    def test_the_configured_starts_and_time(self):
        self.limits(decision_retries=2, decision_wait='10m')
        rec = self.begin(subject={'session': 'no-such-session', 'prompt': 'p1', 'story': '2'})
        self.assertEqual(self.times(rec), ([600], 600))
        rec = self.fail_start(self.fail_start(rec))
        self.assertEqual((rec['state'], len(rec['starts'])), ('running', 3))
        self.assertEqual(self.notes(), [])  # a retry is left: no problem
        self.assert_gave_up(self.fail_start(rec), 'no-result')
        self.assertEqual(len(self.launch.calls), 3)

    def test_a_new_time_applies_at_the_next_start_only(self):
        self.limits(decision_wait='10m')
        rec = self.begin()
        self.limits(decision_wait='20m')
        rec = self.advance(rec)  # the start that runs keeps its time
        self.assertEqual(self.times(rec), ([600], 600))
        self.assertEqual(self.times(self.fail_start(rec)), ([600, 1200], 1200))

    def test_the_flag_of_the_record_wins_over_the_config(self):
        self.limits(decision_wait='10m')
        rec = self.fail_start(self.begin(timeout=90))
        self.assertEqual(self.times(rec), ([90, 90], 90))

    def test_an_old_start_with_no_time_uses_the_record_else_the_default(self):
        self.limits()
        self.launch.fail.append(common.LockTimeout('busy'))  # the start stays open
        rec = self.begin()
        stored = decide.read_record(self.flow, rec['id'])
        for record, want in ((1200, 1200), (None, 2400)):
            with self.subTest(record=record):
                del stored['starts'][-1]['timeout_s']
                decide.save(dict(stored, timeout_s=record))
                self.launch.fail.append(common.LockTimeout('busy'))
                self.advance(rec)
                self.assertEqual(self.launch.calls[-1]['extra']['timeout_s'], want)
                stored['starts'][-1]['timeout_s'] = 0

    def test_a_retry_waits_and_keeps_the_result_and_its_time(self):
        self.limits(decision_retry_delay='5m')
        rec = self.begin()
        self.end(rec, result={'outcome': 'gave-up', 'summary': 'no answer'})
        rec = self.advance(rec)
        self.assertEqual((rec['state'], len(self.launch.calls)), ('waiting', 1))
        self.assertTrue(decide.result_file(self.flow, rec['id']).exists())
        entry = common.read_json(common.flow_dir(self.flow) / 'retry.json')['entries']
        [(key, value)] = entry.items()
        self.assertEqual(key, f"decision|flow|{rec['id']}")
        with mock.patch.object(common, 'now', return_value=value['next'] - 1):
            self.assertEqual(self.advance(rec)['state'], 'waiting')
        with mock.patch.object(common, 'now', return_value=value['next']):
            rec = self.advance(rec)
        self.assertEqual((rec['state'], len(self.launch.calls)), ('running', 2))
        self.assertFalse(decide.result_file(self.flow, rec['id']).exists())

    def test_a_resume_during_the_delay_takes_the_place_of_the_retry(self):
        self.limits(decision_retry_delay='5m')
        rec = self.fail_start(self.begin())
        self.assertEqual(rec['state'], 'waiting')
        sid = '20991231-235959-decide-beef'  # `AP resume` of the failed session
        self.make_session(self.flow, sid, kind='decide', restore_from=rec['session'],
                          created=common.now() + 1)
        common.write_json(self.folder(sid) / 'state.json', {'status': 'running'})
        with mock.patch.object(decidecheck, 'check', return_value=(True, None)), \
                mock.patch.object(sessions, 'session_lost', return_value=False), \
                mock.patch.object(common, 'now', return_value=common.now() + 600):
            rec = self.advance(rec)
            self.assertEqual((rec['state'], rec['session']), ('running', sid))
            self.end(rec, result={'outcome': 'answered', 'summary': 'done'})
            rec = self.advance(rec)
        self.assertEqual((rec['outcome'], len(rec['starts']), len(self.launch.calls)),
                         ('answered', 1, 1))

    def retry_is_due(self):
        """A waiting decision with its result, and the time when its delay is over."""
        self.limits(decision_retry_delay='5m')
        rec = self.begin()
        self.end(rec, result={'outcome': 'gave-up', 'summary': 'no answer'})
        return self.advance(rec), common.now() + 600

    def test_a_job_that_changed_during_the_delay_starts_no_model(self):
        rec, later = self.retry_is_due()
        Path(rec['job']).write_text('another job', encoding='utf-8')
        with mock.patch.object(common, 'now', return_value=later):
            rec = self.advance(rec)
        self.assert_gave_up(rec, 'job-changed')
        self.assertEqual(len(self.launch.calls), 1)

    def test_no_retry_while_a_resume_runs(self):
        rec, later = self.retry_is_due()
        lock = journal.ops_dir(sdir=self.folder(rec['session'])) / 'resume.lock'
        with mock.patch.object(common, 'now', return_value=later):
            with common.file_lock(lock):  # `AP resume` holds it until its session exists
                rec = self.advance(rec)
                # not saved: a model may start, so no caller takes the decision as over
                self.assertEqual((rec['state'], len(self.launch.calls)), ('running', 1))
                self.assertEqual(decide.read_record(self.flow, rec['id'])['state'], 'waiting')
                self.assertTrue(decide.result_file(self.flow, rec['id']).exists())
            self.assertEqual(self.advance(rec)['state'], 'running')
        self.assertEqual(len(self.launch.calls), 2)

    def test_no_abandoned_decision_settles_while_a_resume_runs(self):
        good = {'outcome': 'answered', 'summary': 'done'}
        for delay, result, outcome in (('5m', None, 'gave-up'), ('0s', good, 'answered')):
            with self.subTest(outcome), \
                    mock.patch.object(decidecheck, 'check', return_value=(True, None)):
                self.limits(decision_retry_delay=delay)
                rec = self.begin()
                self.end(rec, result=result)
                if result is None:
                    rec = self.advance(rec)  # it waits for its retry
                lock = journal.ops_dir(sdir=self.folder(rec['session'])) / 'resume.lock'
                with common.file_lock(lock):
                    self.assertEqual(self.abandon(rec)['state'], 'running')
                self.assertEqual(self.abandon(rec)['outcome'], outcome)

    def test_a_resume_that_comes_after_the_check_keeps_the_result(self):
        rec, later = self.retry_is_due()
        old, real = rec['session'], control.no_resume

        def resume_then_lock(session):
            self.make_session(self.flow, '20991231-235959-decide-beef', kind='decide',
                              restore_from=old, created=later)
            return real(session)

        with mock.patch.object(common, 'now', return_value=later), \
                mock.patch.object(control, 'no_resume', resume_then_lock):
            self.advance(rec)
        self.assertEqual(len(self.launch.calls), 1)
        self.assertTrue(decide.result_file(self.flow, rec['id']).exists())

    def test_a_resume_that_comes_after_the_check_keeps_its_questions(self):
        self.limits(decision_retry_delay='5m')
        rec = self.begin()
        self.end(rec)
        old, real, asked = rec['session'], control.no_resume, []

        def resume_then_lock(session):
            self.make_session(self.flow, '20991231-235959-decide-beef', kind='decide',
                              restore_from=old, created=common.now() + 1)
            asked.append(questions.add(self.flow, f"decision-{rec['ref']}", 'Which side?',
                                       'both changed', 'recovery')['qid'])
            return real(session)

        with mock.patch.object(control, 'no_resume', resume_then_lock):
            self.advance(rec)
        self.assertEqual([q['qid'] for q in flows.flow_questions(self.flow)
                          if flows.unanswered(q)], asked)

    def test_a_resume_that_fails_gets_the_full_delay(self):
        self.limits(decision_retry_delay='5m')
        rec = self.fail_start(self.begin())
        sid, start = '20991231-235959-decide-beef', common.now()
        self.make_session(self.flow, sid, kind='decide', restore_from=rec['session'],
                          created=start + 1)
        common.write_json(self.folder(sid) / 'state.json', {'status': 'running'})
        with mock.patch.object(sessions, 'session_lost', return_value=False), \
                mock.patch.object(common, 'now', return_value=start + 60):
            rec = self.advance(rec)
        with mock.patch.object(common, 'now', return_value=start + 900):
            rec = self.fail_start(rec)  # long after the first failure
        self.assertEqual((rec['state'], len(self.launch.calls)), ('waiting', 1))
        with mock.patch.object(common, 'now', return_value=start + 1200):
            rec = self.advance(rec)
        self.assertEqual((rec['state'], len(self.launch.calls)), ('running', 2))

    def test_no_give_up_while_a_resume_runs(self):
        self.limits(decision_retries=0)
        rec = self.begin()
        self.end(rec)
        lock = journal.ops_dir(sdir=self.folder(rec['session'])) / 'resume.lock'
        with common.file_lock(lock):  # `AP resume` of the last try
            self.assertEqual(self.advance(rec)['state'], 'running')
            self.assertEqual(self.driver_questions(), [])
        self.assert_gave_up(self.advance(rec), 'no-result')

    def test_a_failed_cancel_of_a_model_question_runs_again_during_the_delay(self):
        self.limits(decision_retry_delay='5m')
        rec = self.begin()
        asked = questions.add(self.flow, f"decision-{rec['ref']}", 'Which side?', 'both changed',
                              'recovery')['qid']
        self.end(rec)
        open_ids = lambda: [q['qid'] for q in flows.flow_questions(self.flow)
                            if flows.unanswered(q)]
        with mock.patch.object(questions, 'cancel', side_effect=common.LockTimeout('busy')):
            rec = self.advance(rec)
        self.assertEqual((rec['state'], open_ids()), ('waiting', [asked]))
        rec = self.advance(rec)
        self.assertEqual((rec['state'], open_ids()), ('waiting', []))

    def test_a_kill_after_a_failed_resume_keeps_the_failure_time(self):
        self.limits(decision_retry_delay='5m')
        rec = self.fail_start(self.begin())
        sid, start = '20991231-235959-decide-beef', common.now()
        self.make_session(self.flow, sid, kind='decide', restore_from=rec['session'],
                          created=start + 1)
        common.write_json(self.folder(sid) / 'state.json', {'status': 'failed'})
        with mock.patch.object(common, 'now', return_value=start + 60), \
                mock.patch.object(decidebudget, 'has_start', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.advance(rec)  # the failure is in retry.json, the record is not saved
        with mock.patch.object(common, 'now', return_value=start + 200):
            self.advance(rec)
        with mock.patch.object(common, 'now', return_value=start + 400):
            rec = self.advance(rec)
        self.assertEqual((rec['state'], len(self.launch.calls)), ('running', 2))

    def test_a_second_launch_of_a_failed_resume_keeps_its_result(self):
        good = {'outcome': 'answered', 'summary': 'done'}
        for ran in ('running', 'done'):  # the next pass finds its model at work, or ended
            with self.subTest(ran), \
                    mock.patch.object(decidecheck, 'check', return_value=(True, None)), \
                    mock.patch.object(sessions, 'session_lost', return_value=False):
                self.limits(decision_retry_delay='5m')
                rec = self.fail_start(self.begin())
                calls, start = len(self.launch.calls), common.now()
                sid = f'20991231-235959-decide-{ran}'
                self.make_session(self.flow, sid, kind='decide', restore_from=rec['session'],
                                  created=start + 1)
                state = self.folder(sid) / 'state.json'
                common.write_json(state, {'status': 'failed'})  # no supervisor registered
                rec = self.advance(rec)
                self.assertEqual((rec['state'], rec['session']), ('waiting', sid))
                # the resume runs again, with the id that its journal reserved
                common.write_json(state, {'status': ran, 'pid': os.getpid()})
                decide.result_file(self.flow, rec['id']).write_text(json.dumps(good),
                                                                    encoding='utf-8')
                with mock.patch.object(common, 'now', return_value=start + 900):
                    rec = self.advance(rec)
                    if ran == 'running':
                        self.assertEqual((rec['state'], rec['session']), ('running', sid))
                        common.write_json(state, {'status': 'done', 'pid': os.getpid()})
                        rec = self.advance(rec)
                self.assertEqual((rec['outcome'], len(self.launch.calls)), ('answered', calls))

    def test_the_resume_lock_covers_a_session_that_comes_before_the_lock(self):
        rec = self.begin()
        old, new, real = rec['session'], '20991231-235959-decide-beef', guard.session_metas
        with contextlib.ExitStack() as other:  # the resume of the new session

            def read_then_resume():
                found = real()
                if new not in found and not self.folder(new).exists():
                    self.make_session(self.flow, new, kind='decide', restore_from=old,
                                      created=common.now() + 1)
                    path = journal.ops_dir(sdir=self.folder(new)) / 'resume.lock'
                    other.enter_context(common.file_lock(path))
                return found

            with mock.patch.object(guard, 'session_metas', read_then_resume), \
                    control.no_resume(old) as free:
                self.assertFalse(free)

    def unregistered(self, sid, **meta):
        """A session folder whose supervisor never registered: its launch stopped or failed."""
        self.make_session(self.flow, sid, kind='decide', **meta)
        common.write_json(self.folder(sid) / 'state.json', {'status': 'starting'})

    def test_a_resume_after_a_launch_error_starts_no_second_model(self):
        self.limits(decision_retry_delay='5m')
        self.launch.fail = [OSError('no supervisor')]
        rec = self.begin()
        old, new = rec['session'], '20991231-235959-decide-beef'
        self.unregistered(old)  # it stays so also after `AP resume`
        self.make_session(self.flow, new, kind='decide', restore_from=old,
                          created=common.now() + 1)
        common.write_json(self.folder(new) / 'state.json', {'status': 'running'})
        rec = self.advance(rec)
        self.assertEqual((rec['state'], rec['session'], len(self.launch.calls)),
                         ('running', new, 1))

    def test_no_second_launch_while_a_resume_runs(self):
        self.launch.fail = [common.LockTimeout('busy')]
        rec = self.begin()
        self.unregistered(rec['session'])
        lock = journal.ops_dir(sdir=self.folder(rec['session'])) / 'resume.lock'
        with common.file_lock(lock):  # its new session has no folder yet
            self.advance(rec)
            self.assertEqual(len(self.launch.calls), 1)
        self.assertEqual(self.advance(rec)['state'], 'running')
        self.assertEqual(len(self.launch.calls), 2)

    def test_a_resume_that_stopped_before_its_supervisor_is_lost(self):
        self.launch.fail = [OSError('no supervisor')]
        self.limits(decision_retry_delay='5m')
        rec = self.begin()
        old, new = rec['session'], '20991231-235959-decide-beef'
        self.unregistered(old)
        self.unregistered(new, restore_from=old, created=common.now() + 1)
        lock = journal.ops_dir(sdir=self.folder(old)) / 'resume.lock'
        with common.file_lock(lock):  # the resume may still start its supervisor
            self.assertEqual(self.advance(rec)['state'], 'running')
        rec = self.advance(rec)
        self.assertEqual((rec['state'], rec['fix'], len(self.launch.calls)),
                         ('lost', f'AP resume {new}', 1))

    def test_a_session_that_the_retry_replaced_does_not_resume(self):
        rec, later = self.retry_is_due()
        old = rec['session']
        control.check_resume(self.folder(old), self.meta(old))  # during the delay: it may
        with mock.patch.object(common, 'now', return_value=later):
            new = self.advance(rec)['session']
        with self.assertRaisesRegex(flows.FlowError, new):
            control.check_resume(self.folder(old), self.meta(old))
        control.check_resume(self.folder(new), self.meta(new))

    def test_a_kill_after_the_questions_go_leaves_none_open(self):
        self.limits(decision_retry_delay='5m')
        rec = self.begin()
        asked = questions.add(self.flow, f"decision-{rec['ref']}", 'Which side?', 'both changed',
                              'recovery')
        self.end(rec)
        with mock.patch.object(decideask, 'drop_questions', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.advance(rec)
        self.assertEqual(self.advance(rec)['state'], 'waiting')
        self.assertEqual([q['qid'] for q in flows.flow_questions(self.flow)
                          if q['qid'] == asked['qid'] and flows.unanswered(q)], [])

    def test_no_model_starts_while_a_model_question_stays_open(self):
        self.limits()
        rec = self.begin()
        asked = questions.add(self.flow, f"decision-{rec['ref']}", 'Which side?', 'both changed',
                              'recovery')
        with mock.patch.object(questions, 'cancel', side_effect=OSError):
            found = self.fail_start(rec)
        self.assertEqual((found['state'], len(self.launch.calls)), ('waiting', 1))
        found = self.advance(found)
        self.assertEqual((found['state'], len(self.launch.calls)), ('running', 2))
        self.assertEqual([q['qid'] for q in flows.flow_questions(self.flow)
                          if q['qid'] == asked['qid'] and flows.unanswered(q)], [])

    def test_no_resume_while_an_old_model_question_stays_open(self):
        self.limits()
        rec = self.begin()
        questions.add(self.flow, f"decision-{rec['ref']}", 'Which side?', 'both changed',
                      'recovery')
        with mock.patch.object(questions, 'cancel', side_effect=OSError):
            self.fail_start(rec)
        sid = rec['session']
        with self.assertRaisesRegex(flows.FlowError, 'an old question of its decision is open'):
            control.check_resume(self.folder(sid), self.meta(sid))

    def test_a_kill_in_the_cancel_leaves_no_resume_beside_the_old_question(self):
        self.limits()
        rec = self.begin()
        questions.add(self.flow, f"decision-{rec['ref']}", 'Which side?', 'both changed',
                      'recovery')
        with mock.patch.object(questions, 'cancel', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.fail_start(rec)
        sid = rec['session']
        with self.assertRaisesRegex(flows.FlowError, 'an old question of its decision is open'):
            control.check_resume(self.folder(sid), self.meta(sid))
        self.assertEqual((self.advance(rec)['state'], len(self.launch.calls)), ('running', 2))

    def test_the_resume_check_reads_the_record_from_the_mirror(self):
        self.limits(decision_retries=0)
        rec = self.begin()
        self.assert_gave_up(self.fail_start(rec), 'no-result')
        sid = rec['session']
        record = decide.folder(self.flow, rec['id']) / 'decision.json'
        kept = record.with_name('kept.json')
        record.rename(kept)
        with self.assertRaisesRegex(flows.FlowError, 'record of its decision is gone'):
            control.check_resume(self.folder(sid), self.meta(sid))
        with mock.patch.object(common, 'on_lost',
                               lambda path: path == record and kept.rename(record)), \
                self.assertRaisesRegex(flows.FlowError, 'its decision ended'):
            control.check_resume(self.folder(sid), self.meta(sid))

    def test_the_driver_question_waits_for_the_cancel_of_the_model_question(self):
        self.limits(decision_retries=0)
        rec = self.begin()
        with mock.patch.object(questions, 'cancel', side_effect=OSError):
            found = self.fail_start(rec)
            self.assertEqual(found['state'], 'asking')
            self.assertNotIn(decide.DRIVER,
                             [q['from'] for q in flows.flow_questions(self.flow)])
        self.assert_gave_up(self.advance(found), 'no-result')

    def test_a_session_of_a_decision_that_gave_up_does_not_resume(self):
        self.limits(decision_retries=0)
        rec = self.begin()
        self.assert_gave_up(self.fail_start(rec), 'no-result')
        with self.assertRaisesRegex(flows.FlowError, 'its decision ended'):
            control.check_resume(self.folder(rec['session']), self.meta(rec['session']))

    def test_a_kill_before_the_count_of_a_try_loses_no_try(self):
        self.limits()
        with mock.patch.object(decidetries, 'count', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.begin()
        self.advance({'ref': f'{self.flow}.d1'})  # the rerun launches the reserved session
        [entry] = common.read_json(common.flow_dir(self.flow) / 'retry.json')['entries'].values()
        self.assertEqual((len(entry['tries']), len(self.launch.calls)), (1, 1))

    def abandon(self, rec):
        with contextlib.redirect_stdout(io.StringIO()):
            return decide.advance(rec['ref'], abandon=True)

    def test_an_abandoned_decision_that_waits_settles_with_no_start_and_no_question(self):
        self.limits(decision_retry_delay='5m')
        rec = self.begin()
        asked = questions.add(self.flow, f"decision-{rec['ref']}", 'Which side?', 'both changed',
                              'recovery')
        rec = self.fail_start(rec)
        self.assertEqual(rec['state'], 'waiting')
        # the model that asked is gone: its question does not stay open for the delay
        self.assertEqual([q['qid'] for q in flows.flow_questions(self.flow)
                          if q['qid'] == asked['qid'] and flows.unanswered(q)], [])
        rec = self.abandon(rec)
        self.assert_gave_up(rec, 'no-result', asked=False)
        with mock.patch.object(common, 'now', return_value=common.now() + 600):
            self.advance(rec)
        self.assertEqual((len(self.launch.calls), self.notes()), (1, []))

    def test_an_abandoned_model_that_still_runs_gets_no_retry(self):
        self.limits()
        rec = self.begin()
        self.assertEqual(self.abandon(rec)['state'], 'running')
        self.assert_gave_up(self.fail_start(rec), 'no-result', asked=False)
        self.assertEqual(len(self.launch.calls), 1)

    def test_an_abandoned_decision_with_a_lost_session_ends_it_and_settles(self):
        self.limits()
        rec = self.begin()
        sdir = self.folder(rec['session'])
        st = common.read_json(sdir / 'state.json')
        common.write_json(sdir / 'state.json', dict(st, pid=dead_pid()))
        self.assertEqual(self.advance(rec)['state'], 'lost')
        self.assert_gave_up(self.abandon(rec), 'session-stopped', asked=False)
        self.assertEqual((common.read_json(sdir / 'state.json')['status'], len(self.launch.calls)),
                         ('stopped', 1))

    def test_an_abandoned_start_that_never_launched_launches_nothing(self):
        self.limits()
        self.launch.fail.append(common.LockTimeout('busy'))  # the start stays open
        rec = self.begin()
        launches = len(self.launch.calls)
        self.assert_gave_up(self.abandon(rec), 'abandoned', asked=False)
        self.assertEqual(len(self.launch.calls), launches)

    def test_a_success_solves_no_newer_failure_and_no_other_event(self):
        self.limits(decision_retries=0)
        subject = {'session': 'no-such-session', 'prompt': 'p1', 'story': '2'}
        first = self.begin(subject=subject)  # it runs, and succeeds late
        newer = self.fail_start(self.begin(subject=subject))
        other = self.fail_start(self.begin(event='run-failed', subject=subject))
        states = lambda: [self.found()[f"decision:2:{r['id']}"][0] for r in (newer, other)]
        with mock.patch.object(decidecheck, 'check', return_value=(True, None)):
            self.end(first, result={'outcome': 'answered', 'summary': 'done'})
            self.assertEqual(self.advance(first)['outcome'], 'answered')
            self.assertEqual(states(), ['open', 'open'])
            last = self.begin(subject=subject)
            qid = questions.add(self.flow, f"decision-{last['ref']}", 'Which?', 'two ways',
                                'recovery')['qid']
            self.end(last, result={'outcome': 'asked', 'qid': qid, 'summary': 'ask the user'})
            self.assertEqual(self.advance(last)['outcome'], 'asked')
        self.assertEqual(states(), ['solved', 'open'])

    def test_the_last_start_writes_one_problem_and_a_later_success_solves_it(self):
        self.limits()
        subject = {'session': 'no-such-session', 'prompt': 'p1', 'story': '2'}
        rec = self.fail_start(self.fail_start(self.begin(subject=subject)))
        self.assert_gave_up(rec, 'no-result')
        pid = f"decision:2:{rec['id']}"
        self.assertEqual(self.found(), {
            pid: ('open', 1, 2, 'the decision model gave no result: no-result')})
        self.advance(rec)
        self.assertEqual(len(self.notes()), 1)
        other = self.begin(subject=dict(subject, prompt='p2'))  # another subject solves nothing
        self.end(other, result={'outcome': 'answered', 'summary': 'done'})
        with mock.patch.object(decidecheck, 'check', return_value=(True, None)):
            self.assertEqual(self.advance(other)['outcome'], 'answered')
            self.assertEqual(self.found()[pid][:2], ('open', 1))
            again = self.begin(subject=subject)
            self.end(again, result={'outcome': 'answered', 'summary': 'done'})
            self.advance(again)
        self.assertEqual(self.found()[pid][:2], ('solved', 2))
        self.assertEqual(self.notes()[-1]['solved_by'], f"decision {again['ref']}")

    def test_a_failure_with_no_retry_writes_its_problem(self):
        self.limits()
        self.programs.clear()
        first = self.begin()  # no program: the start never launches
        self.assertEqual(first['problem'], 'no-cli')
        with mock.patch.object(decide, 'folder_of', return_value=None):
            second = self.begin()
        self.assertEqual(second['problem'], 'no-folder')
        self.assertEqual(self.found(), {
            f"decision:flow:{rec['id']}": (
                'open', 1, 0, f"the decision model gave no result: {rec['problem']}")
            for rec in (first, second)})

    def test_a_stopped_model_writes_no_problem(self):
        self.limits()
        rec = self.begin()
        self.end(rec, status='stopped')
        self.assertEqual(self.advance(rec)['problem'], 'session-stopped')
        self.assertEqual(self.notes(), [])


class EpicSubject(DecisionCase):
    """Story 14, Part B: the story `epic` (the final pull request of an epic) as the subject of a
    decision, over a real epic worktree with a bare remote."""

    EPIC = epicstory.EPIC_ID
    SUBJECT = {'story': EPIC}

    def setUp(self):
        super().setUp()
        self.git = autopilot_epicgit.build(self)

    def result(self, event, subject, outcome='fixed'):
        """The decision after one start whose model wrote outcome."""
        rec = self.begin(event, subject)
        self.end(rec, result={'outcome': outcome, 'summary': 'by the model'})
        return self.advance(rec)

    def conflict(self):
        self.git.move_base({'README.md': 'base text\n'})
        self.git.work({'README.md': 'epic text\n'})
        self.git.open_merge()

    def test_the_model_runs_in_the_epic_worktree_and_a_story_in_its_own_folder(self):
        rec = self.begin('merge-conflict', self.SUBJECT)
        self.assertEqual(rec['folder'], str(self.git.worktree.resolve()))
        self.assertEqual(rec['story'], self.EPIC)
        info = flows.load_flow(self.flow)
        self.assertEqual(decide.folder_of(self.flow, {'story': '2'}, info),
                         str(self.repo.resolve()))  # no worktree of story 2: the repository

    def test_the_epic_is_a_story_in_the_form_of_a_step(self):
        info = flows.load_flow(self.flow)
        step = epicstory.step_of(info)
        self.assertEqual((step['worktree'], step['pr'], step['published_sha'], step['conflicts']),
                         (str(self.git.worktree), autopilot_epicgit.PR, self.git.head(), None))
        self.assertEqual(epicstory.subject('ci-failed', info),
                         {'story': self.EPIC, 'pr': autopilot_epicgit.PR})
        self.assertEqual(epicstory.subject('merge-conflict', info), self.SUBJECT)
        self.assertEqual(conductrec.story({}, self.EPIC)['stage'], 'ended')  # no stage of a story
        self.assertEqual(conductrec.story({}, '2')['stage'], 'worktree')
        self.assertEqual(simplestory.name_of(self.EPIC), 'the epic')
        self.assertTrue(epicstory.is_epic('epic') and not epicstory.is_epic('2'))
        self.assertEqual({epicstory.step_of({}).get(key) for key in ('worktree', 'pr')}, {None})

    def test_a_driver_question_of_the_epic_recommends_a_retry_and_names_the_epic(self):
        rec = self.begin('merge-conflict', self.SUBJECT)
        for _ in range(STARTS):
            self.end(rec, result={'outcome': 'gave-up', 'summary': 'no solution'})
            rec = self.advance(rec)
        q = self.assert_gave_up(rec, 'gave-up')
        self.assertEqual((q['kind'], q['recommend']['summary']), ('question', decide.OPTIONS[1]))
        self.assertIn('(event merge-conflict, the epic)', q['question'])
        for words in (decidebudget.BLOCKS_ONLY, decidebudget.NO_REPLY):
            self.assertNotIn(words, q['reason'])
        self.assertFalse(decidebudget.timed(rec))

    def test_the_brief_of_the_epic_has_the_flow_task_and_no_story_section(self):
        rec = self.begin('merge-conflict', self.SUBJECT)
        conductrec.update_story(self.flow, self.EPIC, stage='ended')  # a story record exists
        text, _ = decidebrief.compose(rec, flows.load_flow(self.flow), 'the base moved')
        self.assertIn('Flow task: add caching', text)
        self.assertNotIn('Story section', text)
        self.assertNotIn('story epic', text)
        self.assertIn('Ids: story=epic', text)

    def test_the_epic_counts_as_one_story_for_the_budget(self):
        self.begin('merge-conflict', self.SUBJECT)
        self.assertEqual([decidebudget.story_starts(self.flow, story)
                          for story in (self.EPIC, '2', None)], [1, 0, 0])

    def test_a_merge_conflict_fix_needs_the_merge_closed_the_base_in_the_branch_and_the_push(self):
        self.conflict()
        self.assertTrue(self.git.merge_open())
        self.assertEqual(epicstory.fixed(flows.load_flow(self.flow)), (False, 'no-merge'))  # open
        self.git.model_merges(push=False, resolve={'README.md': 'both\n'})
        self.assertEqual(epicstory.fixed(flows.load_flow(self.flow)), (False, 'no-merge'))  # local
        self.git.work({'more.txt': 'more\n'})  # a push of the merge and a later commit
        self.assertEqual(epicstory.fixed(flows.load_flow(self.flow)), (True, None))
        self.git.move_base({'base2.txt': 'base again\n'})  # the base moved on: not in the branch
        self.assertEqual(epicstory.fixed(flows.load_flow(self.flow)), (False, 'no-merge'))

    def test_a_lost_remote_gives_no_result_yet_and_a_missing_worktree_no_merge(self):
        with mock.patch.object(epicstory.remotes, 'remote_sha', return_value=None):
            self.assertEqual(epicstory.fixed(flows.load_flow(self.flow)), (False, 'lookup'))
        self.assertEqual(epicstory.fixed({}), (False, 'no-merge'))
        with mock.patch.object(epicstory.remotes, 'fetch_pushed', return_value=(1, 'no network')):
            self.assertEqual(epicstory.fixed(flows.load_flow(self.flow)), (False, 'lookup'))

    def test_the_decision_check_of_the_conflict_reads_the_epic_worktree(self):
        self.conflict()
        rec = self.result('merge-conflict', self.SUBJECT)  # the merge is still open
        self.assert_gave_up(rec, 'no-merge', asked=False)  # a wrong fix: no question, the caller retries
        self.git.model_merges(resolve={'README.md': 'both\n'})
        rec = self.result('merge-conflict', self.SUBJECT)
        self.assertEqual((rec['state'], rec['outcome'], rec['check']), ('settled', 'fixed', 'ok'))

    def test_the_checks_of_the_epic_read_strict_and_for_the_head_of_the_branch(self):
        subject = {'story': self.EPIC, 'pr': autopilot_epicgit.PR}
        rec = {'flow': self.flow, 'subject': subject, 'folder': None, 'starts': [{'end': 1}]}
        head, rules = self.git.head(), cihost.Rules((True,), (), True)
        for states, merge, shown, expect in (
                (['passed'], 'unknown', head, (True, None)),
                (['passed'], 'clean', '0' * 40, (False, 'pending')),  # the host lags behind the push
                ([], 'unknown', head, (False, 'lookup')),  # no checks: they prove nothing
                ([], 'clean', head, (True, None)),
                (['failed'], 'clean', head, (False, 'checks'))):
            with self.subTest(states=states, merge=merge, shown=shown):
                conductrec.update(self.flow, commits={})
                seen = cihost.Read('open', merge, shown, 'master',
                                   tuple(cihost.Check('a', state) for state in states))
                with mock.patch.object(cihost, 'read', return_value=seen), \
                        mock.patch.object(cihost, 'rules', return_value=rules), \
                        mock.patch.object(ciwait, 'POLL_S', 0), \
                        mock.patch.object(ciwait, 'NO_CHECKS_S', 0):
                    self.assertEqual(decidecheck.checks_pass(dict(rec), {}), expect)
        other = dict(rec, subject=dict(subject, pr='https://github.com/o/r/pull/1'))
        self.assertEqual(decidecheck.checks_pass(other, {}), (False, 'new-pr'))


class ConflictFix(DecisionCase):
    """`fixed` of `merge-conflict` for a story: a published resolution of its conflict, over a real
    story worktree and the worktree of the epic branch. No merge of the story is necessary."""

    SUBJECT = {'story': '1'}

    def setUp(self):
        super().setUp()
        self.epic = autopilot_epicgit.build(self)
        self.tree = Path(self.tmp.name) / 'story-1'
        self.git('worktree', 'add', '-q', '-b', 'story-1', str(self.tree), autopilot_epicgit.BRANCH,
                 cwd=self.repo)
        self.old = self.commit('story text\n')
        self.head = self.epic.work({'README.md': 'epic text\n'})
        with flows.edit_flow(self.flow) as info:
            info['steps'] = {'1': {
                'title': 'Crawler', 'state': 'blocked', 'branch': 'story-1',
                'worktree': str(self.tree), 'published_sha': self.old, 'conflict_sha': self.old,
                'conflicts': ['README.md']}}

    def git(self, *argv, cwd=None, check=True):
        return autopilot_epicgit.git(cwd or self.tree, *argv, check=check)

    def commit(self, text):
        """A commit of README.md on the story branch, which also ends an open merge."""
        (self.tree / 'README.md').write_text(text, encoding='utf-8')
        self.git('commit', '-qam', 'work on the story')
        return self.git('rev-parse', 'HEAD')

    def resolve(self):
        """The work of the model with no publish: the epic branch in the story branch."""
        self.git('merge', autopilot_epicgit.BRANCH, check=False)
        return self.commit('both\n')

    def publish(self, sha):
        flows.record_step(self.flow, '1', published_sha=sha)

    def check(self, rec):
        return decidecheck.check(dict(rec), {'outcome': 'fixed'})

    def test_a_published_resolution_is_fixed_and_a_retry_keeps_the_facts_of_the_first_start(self):
        rec = self.begin('merge-conflict', self.SUBJECT)
        self.publish(self.resolve())
        self.end(rec, status='failed')  # the model stopped before its result file
        self.epic.work({'other.txt': 'another story\n'})
        rec = self.advance(rec)
        self.assertEqual((len(rec['starts']), rec['story_sha'], rec['epic_head']),
                         (2, self.old, self.head))
        self.end(rec, result={'outcome': 'fixed', 'summary': 'published already'})
        rec = self.advance(rec)
        self.assertEqual((rec['state'], rec['outcome'], rec['check']), ('settled', 'fixed', 'ok'))
        self.assertEqual(flows.load_flow(self.flow)['steps']['1']['state'], 'blocked')  # no merge

    def test_a_resolution_with_no_published_commit_is_a_wrong_fix_with_no_question(self):
        rec = self.begin('merge-conflict', self.SUBJECT)
        self.resolve()
        self.end(rec, result={'outcome': 'fixed', 'summary': 'resolved, not published'})
        self.assert_gave_up(self.advance(rec), 'no-merge', asked=False)

    def test_the_fix_needs_the_epic_head_and_no_open_merge(self):
        wrong, right = (False, 'no-merge'), (True, None)
        rec = self.begin('merge-conflict', self.SUBJECT)
        self.publish(self.commit('more text of the story\n'))
        self.assertEqual(self.check(rec), wrong)  # a new commit with no epic head
        self.publish(self.resolve())
        self.assertEqual(self.check(rec), right)
        later = self.begin('merge-conflict', self.SUBJECT)  # the next attempt finds the resolution
        self.assertEqual((later['story_sha'], self.check(later)), (self.old, right))
        self.epic.work({'README.md': 'epic text again\n'})
        self.git('merge', autopilot_epicgit.BRANCH, check=False)
        self.assertEqual(self.check(rec), wrong)  # a second merge is open
        self.git('merge', '--abort')
        self.assertEqual(self.check(rec), right)  # the epic head of the start counts
        with mock.patch.object(common, 'run_quiet', return_value=(None, common.TIMED_OUT)):
            self.assertEqual(self.check(rec), wrong)  # Git gives no answer: no proof
        flows.record_step(self.flow, '1', worktree=str(self.tree) + '-gone')
        self.assertEqual(self.check(rec), wrong)

    def test_an_old_record_needs_the_epic_head_of_now_and_another_commit_than_the_conflict(self):
        rec = self.begin('merge-conflict', self.SUBJECT)
        for name in ('story_sha', 'epic_head'):
            del rec[name]
        self.assertEqual(self.check(rec), (False, 'no-merge'))  # the commit that conflicted
        self.publish(self.resolve())
        self.assertEqual(self.check(rec), (True, None))
        self.epic.work({'other.txt': 'another story\n'})
        self.assertEqual(self.check(rec), (False, 'no-merge'))  # the epic has a newer head

    def test_a_story_that_is_merged_already_needs_no_resolution(self):
        rec = self.begin('merge-conflict', self.SUBJECT)
        with flows.edit_flow(self.flow) as info:
            info['steps']['1']['state'] = 'done'
        self.assertEqual(self.check(rec), (True, None))


class LegacyJob(DecisionCase):
    """decide.legacy_repair: a job of 2.2.1 that names a plugin which is gone. The whole repair
    with real processes is in test_autopilot_upgrade_decision."""

    def old_text(self):
        """The job file of the 2.2.1 fixture; the old plugin is in a folder that does not exist."""
        flow, did = legacy_state.manifest()['decision'].split('.')
        path = legacy_state.FIXTURE / 'state/flows' / flow / 'decisions' / did / 'job.md'
        values = {token: str(Path(self.tmp.name) / token.strip('@')) for token in
                  legacy_state.TOKENS}
        return legacy_state.fill(path.read_text(encoding='utf-8'), values)

    def legacy(self, starts=(), **kw):
        """A decision whose last session is lost and whose job has the 2.2.1 form. starts: the
        problems of its earlier starts."""
        rec = self.begin(**kw)
        stored = decide.read_record(self.flow, rec['id'])
        raw = self.old_text().encode('utf-8')
        Path(rec['job']).write_bytes(raw)
        sha = legacy_state.sha256(raw)
        [begun] = stored['starts']
        decide.save(dict(stored, job_sha=sha, starts=[
            *(dict(begun, session=f'old-{n}', end=1, problem=p) for n, p in enumerate(starts)),
            dict(begun, job_sha=sha)]))
        self.state_of(rec, pid=dead_pid())
        self.launch.calls.clear()
        return rec

    def state_of(self, rec, **fields):
        """Change state.json of the session that the test started."""
        path = self.folder(rec['session']) / 'state.json'
        common.write_json(path, dict(common.read_json(path), **fields))

    def problems(self, rec):
        return [s['problem'] for s in rec['starts']]

    def result(self, rec):
        return decide.result_file(self.flow, rec['id'])

    def status_of(self, sid):
        return common.read_json(self.folder(sid) / 'state.json')['status']

    def resumed(self, rec, **state):
        """A session that resumed the lost one of rec, with the values of its state.json."""
        meta = self.meta(rec['session'])
        sid = self.make_session(self.flow, f"{rec['session']}-again", kind='decide',
                                target=rec['ref'], created=meta['created'] + 1, job=rec['job'],
                                argv=meta['argv'], restore_from=rec['session']).name
        path = self.folder(sid) / 'state.json'
        common.write_json(path, dict(common.read_json(path), **state))
        return sid

    def test_a_lost_resume_of_the_old_session_is_replaced(self):
        rec = self.legacy()
        self.state_of(rec, status='stopped', last_error='resumed')
        again = self.resumed(rec, pid=dead_pid())
        found = self.advance(rec)
        self.assertEqual((self.problems(found), len(self.launch.calls)), (['legacy-job', None], 1))
        self.assertEqual(self.status_of(again), 'stopped')

    def test_a_resume_during_the_repair_takes_the_place_of_the_new_start(self):
        rec = self.legacy()
        real, made = decidelegacy.rewrite_job, []

        def resume_then_write(*args):
            made.append(self.resumed(rec, status='running', pid=os.getpid()))
            return real(*args)

        with mock.patch.object(sessions, 'session_lost', return_value=False):
            with mock.patch.object(decidelegacy, 'rewrite_job', resume_then_write):
                self.advance(rec)
            found = self.advance(rec)
        self.assertEqual((found['session'], self.problems(found), self.launch.calls),
                         (made[0], [None], []))
        self.end(found)  # it fails too: the new job is the job of the record, so a retry
        with mock.patch.object(sessions, 'session_lost', return_value=False):
            again = self.advance(found)
        self.assertEqual((again['state'], again['outcome'], len(self.launch.calls)),
                         ('running', None, 1))

    def test_a_resume_after_a_kill_before_the_hash_of_the_new_job_keeps_the_retry(self):
        rec = self.legacy()
        real = decidelegacy.rewrite_job

        def write_then_die(*args):
            real(*args)
            raise KeyboardInterrupt

        with mock.patch.object(decidelegacy, 'rewrite_job', write_then_die), \
                self.assertRaises(KeyboardInterrupt):
            self.advance(rec)
        self.resumed(rec, status='failed', pid=None)
        self.advance(rec)  # the repair saves the hash
        found = self.advance(rec)  # then the failed resume gets its retry
        self.assertEqual((found['state'], found['outcome'], len(self.launch.calls)),
                         ('running', None, 1))

    def test_a_resume_after_a_kill_before_the_new_job_does_not_keep_the_old_one(self):
        rec = self.legacy()
        with mock.patch.object(decidelegacy, 'rewrite_job', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.advance(rec)
        self.resumed(rec, status='failed', pid=None)
        self.advance(rec)  # the repair writes the new job
        self.assertFalse(decidelegacy.stale(rec))
        found = self.advance(rec)  # then the failed resume gets its retry
        self.assertEqual((found['state'], found['outcome'], len(self.launch.calls)),
                         ('running', None, 1))

    def test_no_resume_runs_the_old_job(self):
        rec = self.legacy()
        folder, meta = self.folder(rec['session']), self.meta(rec['session'])
        with mock.patch.object(decidelegacy, 'rewrite_job', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.advance(rec)  # the start is marked, and the job is still the old one
        with self.assertRaisesRegex(flows.FlowError, 'AP flow recover'):
            control.check_resume(folder, meta)

    def test_a_failed_resume_leaves_no_lost_session(self):
        rec = self.legacy()
        self.resumed(rec, status='failed', pid=None)
        self.assertEqual(self.problems(self.advance(rec)), ['legacy-job', None])
        # still lost, it would get `AP resume` from `flow recover`: a second model
        self.assertEqual(self.status_of(rec['session']), 'stopped')

    def test_a_model_process_that_is_not_clear_stops_the_repair(self):
        rec = self.legacy()
        with mock.patch.object(control, 'stop_orphan_runner', side_effect=flows.FlowError('who?')):
            found = self.advance(rec)
        self.assertEqual((found['state'], self.problems(found)), ('lost', [None]))
        self.assertEqual((self.launch.calls, self.status_of(rec['session'])), ([], 'running'))

    def test_a_known_secret_is_in_no_new_job(self):
        rec = self.legacy()
        self.config('notify_webhook_urls = https://ntfy.sh/topic-s3cret-x\n')
        Path(rec['job']).with_name('event.txt').write_text('see topic-s3cret-x', encoding='utf-8')
        before = Path(rec['job']).read_bytes()
        self.assert_gave_up(self.advance(rec), 'secret')
        self.assertEqual((self.launch.calls, Path(rec['job']).read_bytes()), ([], before))

    def test_with_no_saved_event_text_no_model_starts(self):
        rec = self.legacy()
        Path(rec['job']).with_name('event.txt').unlink()
        before = Path(rec['job']).read_bytes()
        self.assert_gave_up(self.advance(rec), 'legacy-job')
        self.assertEqual((self.launch.calls, Path(rec['job']).read_bytes()), ([], before))

    def test_a_long_event_text_keeps_the_number_of_its_cut(self):
        rec = self.advance(self.legacy(text='x' * 50000))
        self.assertIn('[... 38000 characters of the event text left out ...]',
                      Path(rec['job']).read_text(encoding='utf-8'))

    def test_a_new_review_job_holds_each_finding_of_the_plan_session(self):
        """A 2.2.1 job has no findings section: the repair reads them from the plan session."""
        sid, found = '20261209-100000-plan-a1a1', [
            {'n': n, 'severity': 'MAJOR', 'text': f'Task {n} - ' + 'x' * 9000} for n in (1, 2)]
        path = self.make_session(self.flow, sid, kind='plan', created=common.now()) / 'state.json'
        plan = dict(common.read_json(path), status='waiting', waiting={
            'id': 5, 'kind': 'question', 'question': 'Which findings should be applied?',
            'review': {'step': 'apply'}})
        args = {'event': 'review-choice', 'subject': {'session': sid, 'prompt': '5'},
                'findings': found}
        first = self.legacy(**args)
        common.write_json(path, dict(plan, review_findings=found))
        text = Path(self.advance(first)['job']).read_text(encoding='utf-8')
        for one in found:
            self.assertIn(f"\n{one['n']} MAJOR: {one['text']}\n", text)
        self.assertEqual(len(self.launch.calls), 1)

        second = self.legacy(**args)
        common.write_json(path, plan)  # the session has no findings: no model gets a part of the job
        before = Path(second['job']).read_bytes()
        self.assert_gave_up(self.advance(second), 'findings')
        self.assertEqual((self.launch.calls, Path(second['job']).read_bytes()), ([], before))

    def test_the_repair_is_no_failed_start(self):
        rec = self.advance(self.legacy(starts=['no-result']))
        self.assertEqual((rec['state'], self.problems(rec)),
                         ('running', ['no-result', 'legacy-job', None]))
        self.assertEqual((len(self.launch.calls), decidetries.counted_starts(rec)), (1, 2))
        self.end(rec)
        rec = self.advance(rec)  # the one new start fails
        self.assertEqual(self.problems(rec), ['no-result', 'legacy-job', 'no-result'])
        self.assert_gave_up(rec, 'no-result')

    def test_a_decision_with_one_start_keeps_its_retry(self):
        rec = self.advance(self.legacy())
        self.end(rec)
        rec = self.advance(rec)
        self.assertEqual((rec['state'], self.problems(rec)),
                         ('running', ['legacy-job', 'no-result', None]))

    def test_the_budget_of_the_story_counts_each_start(self):
        rec = self.legacy()
        with mock.patch.object(retry, 'story_start_limit', return_value=(1, 'default')):
            rec = self.advance(rec)
        self.assertEqual((self.launch.calls, self.problems(rec)), ([], ['legacy-job']))
        self.assert_gave_up(rec, 'budget')

    def test_a_kill_in_the_repair_is_finished_by_the_next_call(self):
        for name, owner in (('rewrite_job', decidelegacy), ('after_end', decide)):
            with self.subTest(before=name):
                rec = self.legacy()
                with mock.patch.object(owner, name, side_effect=KeyboardInterrupt), \
                        self.assertRaises(KeyboardInterrupt):
                    self.advance(rec)
                self.assertEqual(self.launch.calls, [])
                rec = self.advance(rec)
                self.assertEqual((rec['state'], self.problems(rec)),
                                 ('running', ['legacy-job', None]))
                self.assertEqual(len(self.launch.calls), 1)
                self.assertNotIn('OLD_PLUGIN', Path(rec['job']).read_text(encoding='utf-8'))

    def test_a_kill_after_the_end_of_the_old_session(self):
        rec = self.legacy()
        with mock.patch.object(decide, 'save', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.advance(rec)
        self.assertEqual(common.read_json(self.folder(rec['session']) / 'state.json')['status'],
                         'stopped')
        self.assertEqual(self.problems(self.advance(rec)), ['legacy-job', None])

    def test_a_job_that_cannot_be_written_gives_up(self):
        rec = self.legacy()
        with mock.patch.object(decidelegacy.common, 'atomic_write', side_effect=OSError):
            self.assertEqual(decidelegacy.rewrite_job(rec, self.result(rec), ()),
                             (None, 'legacy-job'))
        with mock.patch.object(decidelegacy, 'rewrite_job', return_value=(None, 'legacy-job')):
            rec = self.advance(rec)
        self.assertEqual(self.launch.calls, [])
        self.assert_gave_up(rec, 'legacy-job')

    def test_a_kill_before_the_question_of_a_failed_repair(self):
        rec = self.legacy()
        with mock.patch.object(decidelegacy, 'rewrite_job', return_value=(None, 'legacy-job')), \
                mock.patch.object(decideask, 'ask', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.advance(rec)
        self.assert_gave_up(self.advance(rec), 'legacy-job')  # the question, and no new repair
        self.assertEqual(self.launch.calls, [])

    def test_a_live_model_stays(self):
        rec = self.legacy()
        for fields in ({'pid': os.getpid()}, {'pid': None, 'status': 'starting'}):
            with self.subTest(fields=fields):
                self.state_of(rec, **fields)
                self.assertFalse(decide.legacy_due(decide.read_record(self.flow, rec['id'])))

    def test_a_start_that_never_registered_is_replaced_after_its_time(self):
        rec = self.legacy()
        self.state_of(rec, pid=None, status='starting')
        path = self.folder(rec['session']) / 'session.json'
        common.write_json(path, dict(common.read_json(path),
                                     created=common.now() - sessionlaunch.REGISTER_WAIT_S - 1))
        self.assertEqual(self.problems(self.advance(rec)), ['legacy-job', None])

    def test_an_end_with_no_result_to_check_is_replaced(self):
        for result in (None, 'no JSON', {'outcome': 'gave-up', 'summary': 'no skill text'}):
            with self.subTest(result=result):
                rec = self.legacy()
                self.end(rec, status='failed', result=result)
                self.assertEqual(self.problems(self.advance(rec)), ['legacy-job', None])

    def test_a_stop_of_the_user_stays(self):
        rec = self.legacy()
        self.state_of(rec, status='stopped', last_error='stopped by user')
        self.assert_gave_up(self.advance(rec), 'session-stopped')
        self.assertEqual(self.launch.calls, [])

    def test_a_result_that_the_old_model_left_is_read(self):
        for status in ('done', 'running'):  # running: its supervisor is dead, so it is lost
            with self.subTest(status=status):
                rec = self.legacy(event='design-format', subject={'file': 'docs/designs/x.md'})
                self.end(rec, status, result={'outcome': 'fixed', 'summary': 'done'})
                decide.repair_flow(self.flow)
                self.assertNotEqual(self.status_of(rec['session']), 'running')  # no `AP resume`
                not_final = (False, decide.decidecheck.NOT_FINAL[0])
                with mock.patch.object(decide.decidecheck, 'check', return_value=not_final):
                    self.assertEqual(self.advance(rec)['state'], 'checking')
                with mock.patch.object(decide.decidecheck, 'check', return_value=(True, None)), \
                        mock.patch.object(decide.ciwait, 'POLL_S', 0):
                    rec = self.advance(rec)
                self.assertEqual((rec['state'], rec['outcome'], self.problems(rec)),
                                 ('settled', 'fixed', [None]))
                self.assertEqual(self.launch.calls, [])

    def test_a_session_that_another_command_moves_stays(self):
        rec = self.legacy()
        # with a busy resume lock a model may start, so the view says `running`
        for lock, state in ((Path('ops', 'resume.lock'), 'running'),
                            (control.guard.MOVE_LOCK, 'lost')):
            with self.subTest(lock=lock), common.file_lock(self.folder(rec['session']) / lock):
                found = self.advance(rec)
                self.assertEqual((found['state'], self.problems(found)), (state, [None]))
        with common.file_lock(decide.folder(self.flow, rec['id']) / 'decision.lock'):
            decide.repair_flow(self.flow)  # no wait and no error
        self.assertEqual(self.launch.calls, [])
        decide.repair_flow(self.flow)
        self.assertEqual(len(self.launch.calls), 1)

    def test_an_error_never_leaves_repair_flow(self):
        self.legacy()
        with mock.patch.object(decide, 'legacy_repair', side_effect=RuntimeError):
            decide.repair_flow(self.flow)
        decide.repair_flow('no-such-flow')
        self.assertEqual(self.launch.calls, [])

    def test_an_event_text_with_an_old_job_is_no_old_job(self):
        rec = self.begin(text=self.old_text())
        self.assertIn('## The Skill Text', Path(rec['job']).read_text(encoding='utf-8'))
        self.assertFalse(decidelegacy.stale(rec))
        self.assertTrue(decidelegacy.stale(self.legacy()))


PR = 'https://github.com/o/r/pull/7'


class Checks(DecisionCase):
    """decidecheck: each outcome against the real state, through decide.advance."""

    def outcome(self, event, subject, outcome, qid=None, then=None):
        """The decision after one start whose model wrote outcome; then() changes the real
        state while the model runs."""
        rec = self.begin(event, subject)
        if then:
            then()
        self.end(rec, result={'outcome': outcome, 'summary': f'{outcome} by the model',
                              **({'qid': qid} if qid else {})})
        return self.advance(rec)

    def session(self, name, **fields):
        """A session of the flow in the repository, written by hand."""
        return self.make_session(self.flow, name, created=common.now(), **fields)

    def waiting(self, name='20261209-100000-plan-a1a1'):
        """A plan session of the flow that waits on its prompt 5."""
        sdir = self.session(name, kind='plan')
        st = common.read_json(sdir / 'state.json')
        common.write_json(sdir / 'state.json', dict(st, status='waiting', waiting={
            'id': 5, 'kind': 'yesno', 'question': 'Go on?'}))
        return sdir


class DebugCommands(DecisionCase):
    """AP decide start, AP decide wait and AP decide show (decidecli), with the launch patched."""

    def run_cli(self, *argv):
        """(exit code, the JSON lines of the output) of the driver command argv."""
        out, code = io.StringIO(), 0
        with contextlib.redirect_stdout(out):
            try:
                cli.main(list(argv))
            except SystemExit as exc:
                code = exc.code
        return code, [json.loads(line) for line in out.getvalue().splitlines()]

    def text_file(self, text=TEXT):
        path = Path(self.tmp.name) / 'event.txt'
        path.write_text(text, encoding='utf-8')
        return str(path)

    def start_cli(self, *extra, event='plan-prompt'):
        return self.run_cli('decide', 'start', '--flow', self.flow, '--event', event,
                            '--text-file', self.text_file(), *extra)

    def assert_refused(self, result, words):
        code, lines = result
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 1)
        self.assertEqual(list(lines[0]), ['error'])
        self.assertIn(words, lines[0]['error'])
        return lines[0]['error']

    def test_start_in_a_quiet_flow_starts_no_model(self):
        self.edit_flow_json(self.flow, state='done')
        code, [line] = self.start_cli('--session', 's1', '--prompt', 'p1')
        self.assertEqual((code, line['decision'], line['session']), (0, None, None))
        self.assertIn('no model', line['note'])
        self.assertEqual(self.launch.calls, [])

    def test_a_wrong_start_gives_one_error_line_and_exit_code_1(self):
        missing = str(Path(self.tmp.name) / 'no-such-file.txt')
        for argv, words in (
                (('--event', 'no-such-event', '--text-file', self.text_file(),
                  '--session', 's1', '--prompt', 'p1'), "unknown event 'no-such-event'"),
                (('--event', 'plan-prompt', '--text-file', self.text_file(), '--session', 's1'),
                 'the event plan-prompt needs --prompt'),
                (('--event', 'ci-failed', '--text-file', self.text_file(), '--story', '2'),
                 'the event ci-failed needs --pr'),
                (('--event', 'plan-prompt', '--text-file', missing, '--session', 's1',
                  '--prompt', 'p1'), 'cannot read --text-file'),
                (('--event', 'plan-prompt', '--text-file', self.text_file(), '--session', 's1',
                  '--prompt', 'p1', '--timeout', '0'), 'the time limit')):
            with self.subTest(argv=argv):
                error = self.assert_refused(self.run_cli('decide', 'start', '--flow', self.flow,
                                                         *argv), words)
                self.assertNotIn('EVENT-TEXT', error)
        self.assert_refused(self.run_cli('decide', 'start', '--flow', 'no-such-flow', '--event',
                                         'plan-prompt', '--text-file', self.text_file(),
                                         '--session', 's1', '--prompt', 'p1'), 'unknown flow')
        self.assertFalse(decide.decisions_dir(self.flow).exists())
        self.assertEqual(self.launch.calls, [])

    def test_show_and_wait_refuse_an_unknown_or_bad_id(self):
        for cmd in ('show', 'wait'):
            for ref, words in ((f'{self.flow}.d9', 'unknown decision'),
                               ('d1', 'bad decision id')):
                with self.subTest(cmd=cmd, ref=ref):
                    self.assert_refused(self.run_cli('decide', cmd, ref), words)


if __name__ == '__main__':
    unittest.main()

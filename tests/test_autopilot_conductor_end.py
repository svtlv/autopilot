"""conductend: the end stages of a story in the conductor (Story 12): publish, CI, fix, merge and
cleanup, then the epic pull request and the end of the flow.

The classes start no conductor process. They make the passes of the conductor in this process over
the fixture of test_autopilot_conductor_fail: a complex flow after `design start`, fake starts of
the story stages, and the fake decision launch with a fake `claude` on the program lookup.
`publish.publish_run`, `epicmerge.merge_step` and `steps.publish_epic` are fakes that write
`flow.json` as the real ones do. The checks come from a fake `gh`, which runs in this process. It shows
the published commit as the head of each request, until a test says something else (`host_has`). The
fixture removes the test-only variable AUTOPILOT_END_STAGES, so the end stages run. `wake.deliver`
records each call: there must be none.
"""

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    cihost, ciwait, common, conductasks, conductci, conductend, conductfix, conductlaunch,
    conductprompt, conductpush, conductrec, control, decide, decidebudget, decidestore, epicmerge,
    epicstory, epicsync, flowcmd, flowdone, flows, openmerge, prhost, publish, questions, remotes,
    report, retry, sessionstop, steps, termreport, wake)
from test_autopilot import python_tool  # noqa: E402
from test_autopilot_conductor_prompt import timer_answer  # noqa: E402
import test_autopilot_conductor_fail as fail_tests  # noqa: E402  (no test runs twice)
import autopilot_fakegh  # noqa: E402  (the fake gh)

CI, MERGE = conductend.CI, conductend.MERGE
RETRY, STOP = conductprompt.RETRY, conductprompt.STOP
STOP_FLOW, TRY_AGAIN = conductend.STOP_FLOW, conductend.TRY_AGAIN
Killed = fail_tests.story_tests.Killed
run_check = autopilot_fakegh.run_check
EPIC = {'branch': 'epic/digest', 'worktree': '/wt/epic', 'remote': 'origin'}
FILES = ['src/app.py', 'src/secret-name.py']
NO_GH = 'pushed only: install and log in to gh to open the pull request'
EPIC_PR = 'https://github.com/o/r/pull/99'


def request(sid, n=0):
    return f'https://github.com/o/r/pull/{n or 10 + int(sid)}'


def commit_of(sid, n):
    """A fake commit: the host shows only a SHA as the head of a request."""
    return f'{int(sid):02x}{n:02x}'.ljust(40, 'a')


EPIC_HEAD = commit_of(99, 0)  # the head of the epic branch


class EndCase(fail_tests.FailCase):
    """The end stages are on; story 1 can go from its run to its merge."""

    def setUp(self):
        super().setUp()
        self.publishes, self.merges, self.epics = [], [], []
        self.epic_closes = []  # the `close` argument of each call of `design publish`
        self.epic_results = []  # what the next calls of `design publish` do instead
        self.epic_drafts = []  # the `draft` argument of each call of `design publish`
        self.final_writes = []  # what the driver wrote on the final request: draft, ready or text
        self.publish_results, self.merge_results = [], []  # what the next calls do instead
        self.conflicts = {}   # story id: the conflict files of the commit in `conflict_of`
        self.epic_on_remote = ''  # what Git reads there; None: it cannot read the remote
        self.has_gh = True    # `design publish` and `publish` can open a request
        self.tool = True      # the driver can start `gh`
        self.kept = []        # the reasons that keep a story worktree
        self.host_shows = {}  # what the proof read of the final request shows in place of the flow
        self.has_commit = prhost.has_commit
        fakebin = Path(self.tmp.name) / 'ci-bin'
        fakebin.mkdir()
        python_tool(fakebin / 'gh', autopilot_fakegh.FAKE_CHECKS)
        self.calls_file = Path(self.tmp.name) / 'ci-calls.jsonl'
        self.answer_file = Path(self.tmp.name) / 'ci-answer'
        self.requests_file = Path(self.tmp.name) / 'ci-requests.json'
        self.run_quiet = common.run_quiet
        self.deliver = mock.Mock()  # a mock that records: a caught error would hide a call
        for patcher in (
                mock.patch.dict(os.environ, {
                    'PATH': f"{fakebin}{os.pathsep}{os.environ['PATH']}",
                    'FAKE_CI_CALLS': str(self.calls_file),
                    'FAKE_CI_ANSWER': str(self.answer_file),
                    'FAKE_CI_REQUESTS': str(self.requests_file)}),
                mock.patch.object(common, 'run_quiet', self.fake_run_quiet),
                mock.patch.object(conductpush, 'epic_remote', return_value=(
                    self.tmp.name, 'origin', 'https://github.com/o/r.git')),
                mock.patch.object(ciwait, 'POLL_S', 0),       # each pass makes a lookup
                mock.patch.object(ciwait, 'ERROR_POLL_S', 0),  # also after an error
                mock.patch.object(ciwait, 'NO_CHECKS_S', 0),  # no checks is a result at once
                mock.patch.object(publish, 'publish_run', self.fake_publish_run),
                mock.patch.object(epicmerge, 'merge_step', self.fake_merge_step),
                mock.patch.object(steps, 'publish_epic', self.fake_publish_epic),
                mock.patch.object(prhost, 'has_commit', self.fake_has_commit),
                mock.patch.object(epicsync, 'sync', self.fake_sync),
                mock.patch.object(remotes, 'remote_sha', self.fake_remote_sha),
                # `/wt/epic` is no worktree, and the fake remote has no base branch
                mock.patch.object(epicstory, 'ahead', return_value=False),
                mock.patch.object(wake, 'deliver', self.deliver),
                mock.patch.object(sys, 'stdout', io.StringIO())):  # the log of the conductor
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop(conductend.SWITCH)  # the patch of os.environ puts it back
        self.edit_flow_json(self.flow, epic=EPIC)
        conductrec.update(self.flow, stage='stories', step='stories', state='running')
        self.checks_pass()

    def tearDown(self):
        self.deliver.assert_not_called()
        super().tearDown()

    def set_done(self, flow, *ids):
        """A story that `design merge` made done has its merge commit too (a name of the fake)."""
        super().set_done(flow, *ids)
        with flows.edit_flow(flow) as info:
            for sid in ids:
                info['steps'][sid].setdefault('merged_sha', f'merged-{sid}')

    def fake_has_commit(self, folder, head, commit):
        """The fake merges are no commits of Git: the head of the epic branch holds each one."""
        return str(commit).startswith('merged-') or self.has_commit(folder, head, commit)

    # the fake gh --------------------------------------------------------------------------------

    def fake_run_quiet(self, argv, *args, **kwargs):
        """`common.run_quiet`: `gh` runs in this process, or it is not there (`self.tool`)."""
        if argv[0] != 'gh':
            return self.run_quiet(argv, *args, **kwargs)
        if not self.tool:
            return None, 'no such file'
        return self.final_write(argv) or self.proof_read(argv) \
            or autopilot_fakegh.FakeHost.run_quiet(argv)

    def proof_read(self, argv):
        """The read of the proof of the final request (`prhost.proof`), or None for another call. The
        host shows the base of the flow and the head of the epic branch, as a real one does, unless
        `host_shows` says something else."""
        if argv[1:4] != ['pr', 'view', EPIC_PR] or argv[-1] != prhost.GH_FIELDS:
            return None
        code, out = autopilot_fakegh.FakeHost.run_quiet(argv)
        if code:
            return code, out
        info = flows.load_flow(self.flow)
        return 0, json.dumps({**json.loads(out), 'baseRefName': info.get('base_branch'),
                              'headRefOid': epicstory.head_of(info), **self.host_shows})

    def final_write(self, argv):
        """The answer to a write of the driver on the final request, or None for another call. The host
        keeps the draft state and the text."""
        if argv[1:4] == ['pr', 'ready', EPIC_PR]:
            draft = '--undo' in argv
            self.final_writes.append('draft' if draft else 'ready')
            self.host_has(EPIC_PR, isDraft=draft)
        elif argv[1] == 'api' and 'PATCH' in argv and argv[-1].startswith('body='):
            self.final_writes.append('text')
            self.host_has(EPIC_PR, body=argv[-1][len('body='):])
        else:
            return None
        return 0, ''

    def final_request(self):
        """(is it a draft, its text) of the final request on the host."""
        shown = common.read_json(self.requests_file, {}).get(EPIC_PR, {})
        return shown.get('isDraft'), shown.get('body') or ''

    def checks(self, *rows, state='OPEN', merge='clean', **fields):
        """The answer of the host: its checks, and its merge state (`clean`, `conflict`, `unknown`)."""
        self.answer_file.write_text(
            autopilot_fakegh.answer(*rows, state=state, merge=merge, **fields))

    def host_has(self, url, **fields):
        """What the host shows for this request only, such as its head (`headRefOid`)."""
        known = common.read_json(self.requests_file, {})
        common.write_json(self.requests_file, {**known, url: {**known.get(url, {}), **fields}})

    def checks_pass(self):
        self.checks(run_check('SUCCESS'))

    def checks_fail(self):
        self.checks(run_check('FAILURE'), run_check('SUCCESS'))

    def checks_run(self):
        self.checks(run_check(status='IN_PROGRESS'))

    def lookups(self):
        """The reads of a request. The calls for its rules do not count."""
        calls = self.calls_file.read_text().splitlines() if self.calls_file.exists() else []
        return sum(json.loads(line)[2] == 'view' for line in calls)

    def no_ci_wait(self):
        """The first read of the host is after the end of `ci_wait` (the config takes one minute or
        more)."""
        real = retry.ci_limits
        patcher = mock.patch.object(retry, 'ci_limits', lambda flow: real(flow)._replace(wait=0))
        patcher.start()
        self.addCleanup(patcher.stop)

    # the fakes of the two commands --------------------------------------------------------------

    def tip(self, sid, wt):
        """The commit that a publish of the story pushes: the tip of its branch, or a new name."""
        if (Path(wt) / '.git').exists():
            return self.git(wt, 'rev-parse', 'HEAD')
        return commit_of(sid, len(self.publishes))

    def fake_publish_run(self, args):
        """`AP publish`: the pushed commit, the request and the run session go to flow.json."""
        sid, wt = args.step, Path.cwd()
        self.publishes.append((sid, args.session, wt.resolve()))
        if self.publish_results:
            return self.publish_results.pop(0)()
        pr, tip = request(sid) if self.has_gh else None, self.tip(sid, wt)
        self.host_has(pr, headRefOid=tip)
        flows.record_step(
            self.flow, sid, published_sha=tip, pr=pr, published_status='done',
            published_session=args.session, pr_skipped=None if pr else publish.NO_TOOL,
            drop=('pr_skipped',) if pr else ('pr',))
        common.emit({'step': sid, 'pushed': True, 'pr': pr and {'url': pr},
                     'skipped': None if pr else NO_GH})

    def fake_remote_sha(self, folder, remote, branch):
        """The commit of a story branch on the remote: what the last publish pushed."""
        if branch == EPIC['branch']:
            return self.epic_on_remote
        [step] = [s for s in flows.load_flow(self.flow)['steps'].values()
                  if s.get('branch') == branch]
        return step.get('published_sha') or ''

    def clean(self, sid):
        """The cleanup of a merged story: it is complete, or `self.kept` says why not."""
        if not self.kept:
            flows.record_step(self.flow, sid, cleaned=True, worktree_removed=True)
        return {'removed': not self.kept, 'done': not self.kept, 'kept': list(self.kept)}

    def fake_merge_step(self, flow, sid, expect=None, expect_pr=None):
        """`AP design merge`: the merge of the published commit, its conflict or its cleanup."""
        step = flows.load_flow(flow)['steps'][sid]
        if step['state'] != 'done' and ((expect and step.get('published_sha') != expect)
                                        or (expect_pr and step.get('pr') != expect_pr)):
            raise epicmerge.CommitChanged('the published commit is not the checked one')
        if step['state'] == 'blocked' and step.get('no_proof') not in (None, expect):
            raise flows.FlowError('no check result permits the merge')
        self.merges.append((sid, step.get('published_sha'), step['state'], Path.cwd().resolve()))
        if self.merge_results:
            return self.merge_results.pop(0)()
        if step['state'] == 'done':
            return {'merged': True, 'state': 'done', 'already': True, 'cleanup': self.clean(sid)}
        files, sha = self.conflicts.get(sid), step['published_sha']
        if files:
            del self.conflicts[sid]  # a new commit resolves it
            flows.set_step(flow, sid, 'blocked', reason='merge conflict',
                           extra={'conflicts': files, 'conflict_sha': sha})
            return {'merged': False, 'state': 'blocked', 'conflicts': files}
        with flows.edit_flow(flow) as info:
            info['steps'][sid].update(state='done', merged_sha=f'merged-{sha}',
                                      merged_at=common.now())
            for key in ('conflicts', 'conflict_sha', 'saved_conflict', 'manual_block',
                        *flows.NO_PROOF):
                info['steps'][sid].pop(key, None)
            flows.free_dependents(info['steps'], sid)
        return {'merged': True, 'state': 'done', 'cleanup': self.clean(sid),
                'ready': flows.ready_steps(flows.load_flow(flow))}

    def fake_sync(self, flow, info, take_base=True):
        """`epicsync.sync`: the epic branch has the base already (the Git tests of the gate use a
        real worktree)."""
        return {'result': 'current', 'merged': False, 'pushed': False, 'files': [], 'head': EPIC_HEAD}

    def fake_publish_epic(self, flow, body=None, title=None, close=True, draft=False):
        """`AP design publish`: the request goes to flow.json, and a flow with no live session and
        every story done is done (the conductor passes `close=False`: its gate closes the flow). draft:
        a problem of the flow is open."""
        self.epics.append(body)
        self.epic_closes.append(close)
        self.epic_drafts.append(draft)
        if self.epic_results:
            return self.epic_results.pop(0)()
        if not self.has_gh:
            return {'pr': None, 'skipped': NO_GH, 'flow_done': False}
        with flows.edit_flow(flow) as info:
            made = {'url': EPIC_PR, 'created': not info['epic'].get('pr'), 'draft': draft}
            info['epic'].update(pr=EPIC_PR, published_at=common.now())
            if draft:
                flowdone.opened_draft(info, made)
            done = close and flowdone.close_epic(info)
        self.host_has(EPIC_PR, isDraft=draft, **({'body': body} if made['created'] else {}))
        return {'pr': made, 'skipped': None, 'flow_done': done, 'draft': draft}

    # helpers ------------------------------------------------------------------------------------

    @staticmethod
    def git(cwd, *args):
        return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True,
                              text=True).stdout.strip()

    def commit(self, sid, name='a.txt'):
        """A commit on the branch of story sid in its worktree (a real repository now)."""
        wt = self.worktree(sid)
        if not (wt / '.git').exists():
            self.git(wt, 'init', '-q')
            self.git(wt, 'checkout', '-q', '-b', self.step_info(sid)['branch'])
        (wt / name).write_text(name, encoding='utf-8')
        self.git(wt, 'add', name)
        self.git(wt, 'commit', '-qm', name)
        return self.git(wt, 'rev-parse', 'HEAD')

    def story(self, sid='1'):
        return super().story(sid)

    def step_info(self, sid='1'):
        return flows.load_flow(self.flow)['steps'][sid]

    def edit_step(self, sid, **fields):
        with flows.edit_flow(self.flow) as info:
            info['steps'][sid].update(fields)

    def stage(self, sid='1'):
        return self.story(sid)['stage']

    def epic_fields(self):
        """The record field `epic` with no `synced` (the time of the last sync of the base)."""
        return {key: value for key, value in (self.record()['epic'] or {}).items()
                if key != 'synced'}

    def ran(self, sid='1'):
        """Story sid with a done run: the stage `ran`; its run session."""
        run = self.to_run(sid)
        self.end(run)
        self.advance()
        self.assertEqual(self.stage(sid), 'ran')
        return run

    def to_ci(self, sid='1'):
        run = self.ran(sid)
        self.advance()
        self.assertEqual(self.stage(sid), 'ci')
        return run

    def to_merge(self, sid='1'):
        """Story sid in the stage `merge`, with checks that passed."""
        run = self.to_ci(sid)
        self.advance()
        self.assertEqual(self.stage(sid), 'merge')
        return run

    def only_story_1(self):
        """The other stories ended: the end of story 1 is the end of the flow."""
        flows.set_step(self.flow, '3', 'failed', reason='by hand')
        flows.set_step(self.flow, '2', 'blocked', reason='by hand')

    def others_merged(self):
        """The other stories are merged and each live session ended: story 1 is the last one."""
        self.set_done(self.flow, '2', '3')
        for session in conductend.live_sessions(self.flow):  # the design and the plan of story 3
            self.end(session)

    def restart(self):
        """A new conductor object, as after a kill."""
        self.conductor.leases.close()
        self.conductor = fail_tests.story_tests.conductor_tests.conductor.Conductor(
            self.flow, 'watchdog')
        self.addCleanup(self.conductor.leases.close)

    def notes(self, text):
        return self.flow_entries(kind='note', text=text)

    def network_off(self, readable=False):
        """The network to the remote of the epic is off inside this context. readable: only its
        address does not answer (a jump host), and Git reads the remote."""
        off = contextlib.ExitStack()
        off.enter_context(mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': 'off'}))
        off.enter_context(mock.patch.object(self, 'epic_on_remote', 'tip' if readable else None))
        return off

    def clock(self):
        """`network_wait` is one hour, and the clock of the driver moves by hand: tick(minutes)."""
        autopilot_fence.limits(self, network_wait='1h')
        real, shift = common.now, [0]
        patcher = mock.patch.object(common, 'now', lambda: real() + shift[0])
        patcher.start()
        self.addCleanup(patcher.stop)

        def tick(minutes):
            shift[0] += minutes * 60
        return tick

    def network_problem(self, subject, cause):
        """The newest note of the problem of a network wait of the conductor, or None."""
        return retry.problems(self.flow).get(f'network:{subject}:{cause}')

    def network_waits(self):
        """The network waits of the flow in retry.json: {`<subject>|<cause>`: the first loss}."""
        data = common.read_json(common.flow_dir(self.flow) / retry.TRIES_FILE, {})
        return {key.partition('|')[2]: entry['started']
                for key, entry in (data.get('entries') or {}).items() if entry['step'] == 'network'}

    def ci_record(self, sid='1'):
        """The CI record of the published commit of the story, None when it has none."""
        return conductrec.commit(self.record(), self.step_info(sid)['published_sha'])

    def problems(self, state='open'):
        """The problem notes of the stories with no proof for their merge."""
        return [note for note in retry.problems(self.flow).values()
                if (note['class'], note['state']) == (conductend.PROOF, state)]

    def cycle(self, event, sid='1'):
        return conductfix.entry_of(self.story(sid), event)

    def newest(self, event, sid='1'):
        """The ref of the newest decision in the cycle of the event."""
        return self.cycle(event, sid)['refs'][-1]

    def asked(self, why, sid='1'):
        """The open question `why` of story sid: it is the question of the story record."""
        ask = self.story(sid)['ask']
        self.assertEqual(ask and ask['why'], why)
        [q] = [q for q in flows.flow_questions(self.flow) if q['qid'] == ask['qid']]
        self.assertTrue(flows.unanswered(q))
        self.assertEqual(
            (q['from'], q['decision'], q['options'], q['recommend']['summary']),
            ('driver', 'recovery', [STOP_FLOW, TRY_AGAIN], STOP_FLOW))
        return q

    def open_questions(self):
        return [q for q in flows.flow_questions(self.flow) if flows.unanswered(q)]

    def model_asks_user(self, event, options=('Ours', 'Stop the story')):
        """The model of the newest decision of the event adds a critical question; its qid."""
        ref = self.newest(event)
        q = questions.add(self.flow, f'decision-{ref}', 'Which side is right?', 'both changed it',
                          'recovery', options=list(options), kind='choice', recommend=1)
        self.model_ends(ref, {'outcome': 'asked', 'qid': q['qid'], 'summary': 'ask the user'})
        self.assertIsNone(self.advance())
        self.assertEqual(self.decision(ref)['outcome'], 'asked')
        return q['qid']

    def decisions(self, event):
        root = decide.decisions_dir(self.flow)
        found = [common.read_json(d / 'decision.json') for d in root.iterdir()
                 if decide.ID_RE.fullmatch(d.name)] if root.is_dir() else []
        return [rec['ref'] for rec in found if rec['event'] == event]


class EpicHead(EndCase):
    """The epic branch has a head, and the host shows it for the final request. (The tests of the gate
    with a real epic worktree are in test_autopilot_conductor_epic.)"""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(epicstory, 'head_of', return_value=EPIC_HEAD)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.host_has(EPIC_PR, headRefOid=EPIC_HEAD)


class Requeue(EpicHead):
    """A timer blocks the last story, the conductor ends, and the user queues it again."""

    def passes(self):
        for _ in range(20):
            out = self.conductor.step()
            if out is not None:
                return out
        raise AssertionError(f'the conductor does not end: {self.record()}')

    def test_the_new_conductor_goes_on_with_the_old_run(self):
        self.others_merged()
        run = self.ran()
        self.publish_results = [lambda: common.die('git push failed')]
        self.assertIsNone(self.conductor.step())
        [q] = self.open_questions()
        timer_answer(self.flow, q['qid'])
        self.assertEqual(self.passes(), {'flow': self.flow, 'conductor': 'done'})
        self.assertEqual((self.states()['1'], self.record()['state']), ('blocked', 'done'))
        counts = len(self.plans), len(self.runs), len(self.publishes)
        with mock.patch.object(conductlaunch, 'start', return_value={'method': 'popen'}) as start:
            out = flowcmd.requeue(self.flow, '1')
        self.assertEqual(out['conductor'], 'started')
        start.assert_called_once_with(self.flow, conductlaunch.REQUEUE)
        self.restart()
        for _ in range(4):
            self.conductor.step()
        self.assertEqual(self.states()['1'], 'done')
        self.assertEqual((len(self.plans), len(self.runs), len(self.publishes)),
                         (counts[0], counts[1], counts[2] + 1))
        self.assertEqual(self.publishes[-1][:2], ('1', run))


class Publishes(EndCase):
    """The stage `ran`: one publish of the run, and the question of a refused one."""

    def test_a_lost_network_asks_nothing_and_the_publish_runs_again(self):
        self.ran()
        self.publish_results = [lambda: common.die('git push failed')] * 2
        with self.network_off():
            for count in (1, 2):
                self.assertIsNone(self.advance())
                self.assertEqual((self.stage(), self.story()['ask'], self.open_questions(),
                                  len(self.publishes)), ('ran', None, [], count))
        text = 'the network is off: the conductor tries the publish of story 1 again'
        [note] = self.notes(text)  # one note for the whole outage, and it names the problem
        self.assertIn('git push failed', note['reason'])
        self.advance()
        self.assertEqual((self.stage(), len(self.publishes)), ('ci', 3))


class LostNetwork(EndCase):
    """The network of a publish or a merge does not come back: one end, a problem and the question."""

    def off(self, tick, *minutes):
        """A pass with no network after each number of minutes; no question comes."""
        with self.network_off():
            for number in minutes:
                tick(number)
                self.assertIsNone(self.advance())
                self.assertEqual((self.story()['ask'], self.open_questions()), (None, []))

    def test_a_publish_with_no_network_ends_with_a_problem_and_the_question(self):
        tick, run = self.clock(), self.ran()
        self.publish_results = [lambda: common.die('git push failed')] * 5
        self.off(tick, 0, 20)
        [first] = self.network_waits().values()
        self.restart()  # a new conductor keeps the time of the first loss
        self.off(tick, 20)
        self.assertEqual((self.network_waits(), self.network_problem('1', 'publish')),
                         ({'1|publish': first}, None))
        tick(20)
        with self.network_off():
            self.assertIsNone(self.advance())
        q = self.asked('publish')
        note = self.network_problem('1', 'publish')
        self.assertEqual(
            (note['state'], note['what'], note['tries'], note['skipped'], note['action']),
            ('open', 'no network for 1h', [first], 'publish of story 1',
             f'AP publish {run} --step 1'))
        self.answer(q, TRY_AGAIN)
        with self.network_off():
            self.advance()  # the answer
            self.advance()  # still no network: the question comes at once, with no second problem
        q = self.asked('publish')
        self.assertEqual(self.network_problem('1', 'publish')['number'], note['number'])
        self.answer(q, TRY_AGAIN)
        self.advance()
        self.advance()
        self.assertEqual((self.stage(), self.network_waits()), ('ci', {}))
        self.assertEqual(self.network_problem('1', 'publish')['state'], 'solved')

    def test_a_merge_with_no_network_ends_and_the_timer_blocks_this_story_only(self):
        tick = self.clock()
        self.to_merge()
        self.merge_results = [lambda: common.die('git push failed')] * 4
        self.off(tick, 0, 20, 20)
        tick(20)
        with self.network_off():
            self.assertIsNone(self.advance())
        q = self.asked('merge')
        self.assertEqual(self.network_problem('1', 'merge')['action'],
                         f'AP design merge 1 --flow {self.flow}')
        timer_answer(self.flow, q['qid'])
        self.assertIsNone(self.advance())
        self.assertEqual((self.states()['1'], flows.load_flow(self.flow)['state']),
                         ('blocked', 'active'))
        # the owner merges it by hand later: the last look solves the problem
        self.edit_step('1', state='done')
        conductend.last_look(self.conductor, flows.load_flow(self.flow))
        self.assertEqual(self.network_problem('1', 'merge')['state'], 'solved')

    def test_a_second_loss_after_a_success_has_a_new_start(self):
        tick = self.clock()
        self.to_merge()
        self.merge_results = [lambda: common.die('git push failed')] * 2
        self.off(tick, 0, 25)
        with self.network_off():  # story 3 has a wait too
            self.assertTrue(conductpush.offline(self.flow, 'publish', 'no route', '3'))
        self.assertEqual(sorted(self.network_waits()), ['1|merge', '3|publish'])
        self.advance()
        self.assertEqual((self.states()['1'], self.network_waits()), ('done', {}))
        with self.network_off():
            for minutes in (10, 25, 25):  # 60 minutes after the first loss of story 3
                tick(minutes)
                self.assertTrue(conductpush.offline(self.flow, 'publish', 'no route', '3'))
            tick(10)  # 60 minutes after the second one
            self.assertFalse(conductpush.offline(self.flow, 'publish', 'no route', '3'))

    def test_another_refusal_with_the_network_on_ends_the_wait(self):
        tick = self.clock()
        self.ran()
        self.publish_results = [lambda: common.die('git push failed')] * 4
        self.off(tick, 0, 25)
        tick(25)
        self.assertIsNone(self.advance())  # the network is back: this refusal is real
        q = self.asked('publish')
        self.assertEqual((self.network_waits(), self.network_problem('1', 'publish')), ({}, None))
        self.answer(q, TRY_AGAIN)
        tick(5)
        self.advance()  # the answer
        self.off(tick, 5)  # 60 minutes after the first loss: a new start
        self.assertEqual(len(self.network_waits()), 1)

    def test_a_refusal_behind_a_jump_host_ends_the_wait(self):
        tick = self.clock()
        self.ran()
        self.publish_results = [lambda: common.die('git push failed')] * 2
        self.off(tick, 0)
        self.assertEqual(len(self.network_waits()), 1)
        with self.network_off(readable=True):  # the address is silent, and Git reads the remote
            self.assertIsNone(self.advance())
        self.asked('publish')
        self.assertEqual(self.network_waits(), {})

    def test_a_push_whose_request_cannot_open_keeps_the_start(self):
        tick = self.clock()
        self.ran()

        def pushed_only():
            common.emit({'step': '1', 'pushed': True, 'pr': None, 'skipped': 'gh: no network'})
        self.publish_results = [pushed_only] * 3
        self.off(tick, 0)
        first = self.network_waits()
        self.off(tick, 20, 20)
        self.assertEqual(self.network_waits(), first)


class Checks(EndCase):
    """The stage `ci`: failed checks, and the results that need the user."""

    def fail_checks(self):
        """Story 1 waits for the first `ci-failed` decision; its ref."""
        self.to_ci()
        self.checks_fail()
        self.assertIsNone(self.advance())
        self.assertEqual(self.stage(), 'ci')
        return self.newest(CI)

    def fixed(self, ref):
        """The model commits a fix, publishes it again, and the new checks pass."""
        with decide.in_folder(self.worktree('1')):
            publish.publish_run(mock.Mock(step='1', session=self.story()['run_session']))
        self.checks_pass()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})

    def replace_request(self):
        """A publish recorded another request for the same commit, and the old one is closed."""
        url = 'https://github.com/o/r/pull/99'
        self.host_has(request('1'), state='CLOSED')
        self.host_has(url, headRefOid=self.step_info()['published_sha'])
        self.edit_step('1', pr=url)
        return url

    def test_a_closed_request_that_was_replaced_blocks_no_story(self):
        for checking in (False, True):
            with self.subTest(checking=checking):
                if checking:
                    self.tearDown()
                    self.doCleanups()
                    self.setUp()
                ref, tick = self.fail_checks(), self.clock()
                said = {'outcome': 'fixed', 'summary': 'fixed the test'}
                if checking:  # the checks run again on the same commit
                    self.checks_run()
                    self.model_ends(ref, said)
                    self.assertIsNone(self.advance())
                    self.assertEqual(self.decision(ref)['state'], 'checking')
                url = self.replace_request()
                self.checks_pass()
                if not checking:
                    for _ in range(3):
                        self.assertIsNone(self.advance())
                    self.assertEqual((self.stage(), self.states()['1'], self.merges),
                                     ('ci', 'running', []))
                    self.model_ends(ref, said)
                for _ in range(4):
                    tick(ciwait.POLL_S)
                    self.advance()
                self.assertEqual((self.decision(ref)['problem'], self.states()['1']),
                                 ('new-pr', 'done'))
                self.assertEqual((len(self.merges), self.step_info()['pr']), (1, url))

    def test_a_lost_decision_of_a_replaced_request_gives_no_merge(self):
        ref, tick = self.fail_checks(), self.clock()
        self.replace_request()
        self.checks_pass()
        autopilot_fence.limits(self, record_retries=0, record_retry_delay='0s')
        flow, did = decidestore.parse_ref(ref)
        (decidestore.folder(flow, did) / decidestore.RECORD).write_text('{', encoding='utf-8')
        model = decidebudget.model_sessions(flow, did)[0]['session']
        real = sessionstop.stop

        def stop(sid, why):  # its model cannot be stopped
            return sessionstop.REGISTERING if sid == model else real(sid, why)

        with mock.patch.object(sessionstop, 'stop', stop):
            for _ in range(4):
                tick(ciwait.POLL_S)
                self.advance()
        self.assertEqual((self.states()['1'], self.merges), ('blocked', []))

    def test_a_stop_answer_of_the_user_wins_over_the_checks_of_a_new_request(self):
        for asks in (True, False):
            with self.subTest(asks=asks):
                if not asks:
                    self.tearDown()
                    self.doCleanups()
                    self.setUp()
                ref = self.fail_checks()
                if asks:
                    qid = self.model_asks_user(CI)
                else:
                    qid = self.model_gives_up(ref)
                    self.advance()
                self.replace_request()
                self.checks_run()
                self.assertIsNone(self.advance())  # the wait for the checks of the new request
                self.choose(qid, 'Stop the story')
                self.checks_pass()
                self.assertEqual((self.advance() or {}).get('conductor'), 'stopped')
                self.assertEqual((self.states()['1'], self.merges), ('running', []))

    def test_the_passed_checks_of_a_new_request_end_the_open_question(self):
        self.fail_checks()
        self.model_asks_user(CI)
        self.replace_request()
        self.checks_pass()
        self.assertIsNone(self.advance())
        self.assertEqual((self.stage(), self.open_questions()), ('merge', []))

    def test_a_push_of_the_user_before_try_the_decision_again_starts_no_model(self):
        ref = self.fail_checks()
        qid = self.model_gives_up(ref)
        self.advance()
        pushed = commit_of('1', 99)  # from another clone: no publish recorded it
        self.host_has(request('1'), headRefOid=pushed)
        self.choose(qid, RETRY)
        with mock.patch.object(conductpush, 'remote_tip', return_value=pushed):
            self.advance()
        self.assertEqual((self.stage(), self.decisions(CI)), ('ran', [ref]))

    def test_the_retry_of_a_gave_up_decision_merges_only_the_commit_that_it_checked(self):
        ref = self.fail_checks()
        qid = self.model_gives_up(ref)
        self.advance()
        checked = self.step_info()['published_sha']
        self.checks_pass()
        real, later = cihost.read, commit_of('1', 99)

        def read(*args, **kwargs):
            found = real(*args, **kwargs)
            flows.record_step(self.flow, '1', published_sha=later)  # a publish meanwhile
            return found

        self.choose(qid, RETRY)
        with mock.patch.object(cihost, 'read', side_effect=read):
            self.advance()
        self.assertEqual(self.decision(ref)['sha'], checked)
        self.assertEqual((self.stage(), self.story()['ci']['sha']), ('merge', checked))
        self.advance()  # the merge refuses the commit that nobody checked
        self.assertEqual((self.stage(), self.story()['ci']['sha'], self.merges),
                         ('ci', later, []))

    def test_a_failed_check_that_is_not_required_starts_the_fix_cycle(self):
        self.to_ci()
        self.checks(run_check('SUCCESS'), run_check('FAILURE', name='lint', required=False))
        self.advance()
        self.assertEqual((self.stage(), len(self.decisions(CI)), self.merges), ('ci', 1, []))

    def test_a_head_that_is_not_the_published_commit_merges_nothing(self):
        self.to_ci()
        self.host_has(request('1'), headRefOid=commit_of('1', 77))  # its checks passed
        for _ in range(2):
            self.advance()
        self.assertEqual((self.stage(), self.ci_record()['cause'], self.merges),
                         ('ci', 'other-head', []))
        with mock.patch.object(conductpush, 'newer', return_value=True):  # the user pushed it
            self.advance()  # it waits for no `ci_wait`
        self.assertEqual((self.stage(), self.merges), ('ran', []))

    def test_a_publish_during_the_wait_moves_the_wait_to_the_new_commit(self):
        self.to_ci()
        self.checks_run()
        self.advance()
        later = commit_of('1', 99)
        self.edit_step('1', published_sha=later)  # `AP publish` while the old checks still run
        self.host_has(request('1'), headRefOid=later)
        self.advance()
        self.assertEqual((self.stage(), self.story()['ci']['sha'], self.merges),
                         ('ci', later, []))

    def test_a_story_that_changes_during_the_read_gets_no_result_in_this_pass(self):
        self.to_ci()
        real = cihost.read

        def read(*args, **kwargs):
            found = real(*args, **kwargs)
            flows.set_step(self.flow, '1', 'failed', reason='by hand')
            return found
        with mock.patch.object(cihost, 'read', side_effect=read):
            self.assertIsNone(self.advance())
        self.assertEqual((self.stage(), self.states()['1'], self.merges), ('ci', 'failed', []))

    def test_a_request_that_is_replaced_during_the_read_gets_no_result_of_the_old_one(self):
        self.to_ci()
        self.checks(state='CLOSED')
        real, urls = cihost.read, []

        def read(*args, **kwargs):
            found = real(*args, **kwargs)
            urls.append(self.replace_request())  # a publish by hand
            return found

        with mock.patch.object(cihost, 'read', side_effect=read):
            self.assertIsNone(self.advance())
        self.assertEqual((len(urls), self.stage(), self.states()['1'], self.problems()),
                         (1, 'ci', 'running', []))
        self.checks_pass()
        self.advance()
        self.assertEqual((self.stage(), self.story()['ci']['url']), ('merge', urls[0]))

    def test_a_result_of_an_older_commit_blocks_nothing(self):
        self.to_ci()
        later = commit_of('1', 99)
        self.checks(state='CLOSED')
        self.edit_step('1', published_sha=later)  # a publish after the start of this wait
        self.advance()
        self.assertEqual((self.stage(), self.story()['ci']['sha'], self.states()['1']),
                         ('ci', later, 'running'))
        self.assertEqual(self.problems(), [])

    def test_try_again_of_the_owner_starts_the_wait_again_and_a_timer_does_not(self):
        self.to_ci()
        self.checks_run()
        self.advance()
        sha, url = self.step_info()['published_sha'], request('1')
        for by, answer, result, state in (
                ('user', lambda q: self.answer(q, TRY_AGAIN), None, 'running'),
                ('timer', lambda q: timer_answer(self.flow, q['qid']), 'unfinished', 'blocked')):
            with self.subTest(by=by):
                conductrec.update_commit(self.flow, sha, {'url': url, 't': 5, 'result': 'closed'})
                q = questions.add(self.flow, 'driver', f'An old question ({by})', 'x', 'recovery',
                                  kind='choice', options=[STOP_FLOW, TRY_AGAIN], recommend=2)
                conductrec.update_story(  # an older driver asked it
                    self.flow, '1', ask={'qid': q['qid'], 'why': 'ci-other', 'session': None})
                self.assertIsNone(self.advance())
                self.assertEqual(self.story()['ask']['qid'], q['qid'])  # it waits for the answer
                answer(q)
                self.advance()
                self.assertEqual((self.story()['ask'], self.ci_record()['t'] == 5),
                                 (None, by == 'timer'))
                self.advance()  # each answer reads the checks again. The old wait is over
                self.assertEqual((self.ci_record()['result'], self.states()['1']), (result, state))


class UnsavedChecks(EndCase):
    """A kill left a `ci-failed` decision with no saved ref, and its model works."""

    def published_by_its_model(self):
        """The decision started, a kill lost its ref, and its model published a new commit."""
        self.ran()
        self.commit('1')  # the story worktree is a real repository
        self.assertIsNone(self.advance())
        self.checks_fail()
        with mock.patch.object(conductfix, 'save', side_effect=Killed('save')), \
                self.assertRaises(Killed):
            self.advance()  # the first decision starts
        self.restart()
        self.commit('1', 'fix.txt')
        with decide.in_folder(self.worktree('1')):  # its model publishes, and it still runs
            publish.publish_run(mock.Mock(step='1', session=self.story()['run_session']))
        self.checks_pass()

    def waits_for_its_model(self):
        for _ in range(3):
            self.assertIsNone(self.advance())
        self.assertEqual((self.stage(), self.merges), ('ci', []))
        self.assertEqual(self.cycle(CI)['refs'], sorted(self.decisions(CI)))

    def test_a_commit_of_its_model_does_not_merge_while_it_works(self):
        self.published_by_its_model()
        self.waits_for_its_model()

    def test_a_new_request_of_its_model_does_not_merge_while_it_works(self):
        self.published_by_its_model()
        url = 'https://github.com/o/r/pull/99'
        self.host_has(url, headRefOid=self.step_info()['published_sha'])
        self.edit_step('1', pr=url)  # the old request was closed, and the publish took this one
        self.waits_for_its_model()


class Proof(EndCase):
    """A story with no proof for its merge: a problem, a blocked story and no question."""

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, host_retries=0, fix_retries=0)
        self.no_ci_wait()

    def assert_blocked(self, key, sid='1'):
        """The story is blocked for this key of `WITH_NO_PROOF`, and nobody is asked; its problem."""
        step, (what, action, _) = self.step_info(sid), conductasks.WITH_NO_PROOF[key]
        self.assertEqual((step['state'], step['no_proof']), ('blocked', step['published_sha']))
        self.assertTrue(conductend.ended(step))
        self.assertIn(what, step['reason'])
        self.assertEqual((self.open_questions(), self.merges), ([], []))
        [note] = [note for note in self.problems() if note['subject'] == sid]
        self.assertEqual((note['what'], note['cause']), (what, step['published_sha']))
        self.assertTrue(note['action'].startswith(action), note['action'])
        self.assertIn(flows.requeue_command(self.flow, sid), note['action'])
        return note

    def again(self):
        """Story 1 waits for the checks of its commit once more, as with no pass before."""
        with flows.edit_flow(self.flow) as info:
            info['steps']['1']['state'] = 'running'
            for name in flows.NO_PROOF:
                info['steps']['1'].pop(name, None)
        conductrec.update(self.flow, commits={})
        conductrec.update_story(self.flow, '1', stage='ci', ask=None, ci=conductci.new(
            request('1'), self.step_info()['published_sha']))

    def test_each_result_that_proves_nothing_blocks_the_story_and_asks_nothing(self):
        self.to_ci()
        for key, rows, fields in (
                ('closed', (), {'state': 'CLOSED'}),
                ('unavailable', (run_check('CANCELLED', name='mac'),), {}),
                ('unfinished', (run_check(status='IN_PROGRESS', name='mac'),), {}),
                ('skip-refused', (run_check('SKIPPED', name='mac'),),
                 {'mergeStateStatus': 'BLOCKED'}),
                ('other-head', (run_check('SUCCESS'),), {})):
            with self.subTest(key=key):
                self.again()
                self.checks(*rows, **fields)
                if key == 'other-head':
                    self.host_has(request('1'), headRefOid=commit_of('1', 77))
                self.assertIsNone(self.advance())
                note = self.assert_blocked(key)
                self.assertEqual(note['names'], ['mac'] if rows and key != 'other-head' else [])
                self.assertIn(request('1'), note['action'])
        self.advance()
        self.assertEqual((self.stage(), self.decisions(CI)), ('ended', []))  # no fix attempt
        self.assertEqual(self.states(), {'1': 'blocked', '2': 'blocked', '3': 'planning'})

    def test_a_skipped_check_merges_only_when_the_host_accepts_it_or_it_is_optional(self):
        self.to_ci()
        blocked = {'mergeStateStatus': 'BLOCKED'}
        for rows, fields, result in (
                ([run_check('SKIPPED')], {}, 'skipped'),  # required, and the host accepts it
                ([run_check('SKIPPED'), run_check('SUCCESS', name='unit')], {}, 'passed'),
                ([run_check('SKIPPED', name='docs', required=False), run_check('SUCCESS')],
                 blocked, 'passed'),
                ([run_check('SKIPPED'), run_check('SUCCESS', name='unit')], blocked,
                 'skip-refused')):
            with self.subTest(rows=rows, fields=fields):
                self.again()
                self.checks(*rows, **fields)
                self.advance()
                self.assertEqual((self.ci_record()['result'], self.stage()),
                                 (result, 'ci' if result == 'skip-refused' else 'merge'))
        self.assert_blocked('skip-refused')
        self.again()  # and an accepted skip ends in a merge
        self.checks(run_check('SKIPPED'))
        self.advance()
        self.advance()
        self.assertEqual((self.states()['1'], len(self.merges)), ('done', 1))

    def test_a_missing_host_tool_merges_nothing(self):
        self.has_gh = self.tool = False
        self.ran()
        self.advance()  # the publish pushed the branch and opened no request
        self.assertEqual((self.stage(), self.story()['ci']['url']), ('ci', None))
        self.advance()
        self.assert_blocked('no-request')

    def test_a_host_tool_that_goes_away_after_the_publish_merges_nothing(self):
        self.to_ci()
        self.tool = False
        self.advance()
        self.assert_blocked('unknown')

    def test_only_a_remote_with_no_host_needs_no_checks(self):
        self.ran()
        with mock.patch.object(conductpush, 'epic_remote',
                               return_value=(self.tmp.name, 'origin', self.tmp.name)):
            self.advance()
            self.assertEqual(self.stage(), 'merge')
            self.advance()
        self.assertEqual((self.states()['1'], self.lookups()), ('done', 0))

    def test_an_old_story_in_the_stage_merge_gets_its_proof_first(self):
        self.to_merge()
        conductrec.update(self.flow, commits={})  # an older driver kept no CI record of a commit
        self.advance()
        self.assertEqual((self.stage(), self.merges), ('ci', []))
        self.advance()
        self.advance()
        self.assertEqual((self.states()['1'], len(self.merges)), ('done', 1))

    def test_a_merge_that_a_kill_stopped_goes_on_with_no_new_checks(self):
        self.to_merge()
        conductrec.update(self.flow, commits={})
        self.edit_step('1', state='merging', merging_sha=self.step_info()['published_sha'])
        lookups = self.lookups()
        self.advance()
        self.assertEqual((self.states()['1'], self.lookups()), ('done', lookups))

    def test_an_independent_story_merges_beside_a_blocked_one_and_starts_its_dependents(self):
        self.edit_step('2', depends_on=['3'])
        self.to_ci('1')
        self.checks(state='CLOSED')
        self.advance()
        self.assertEqual(self.states(), {'1': 'blocked', '2': 'queued', '3': 'planning'})
        self.host_has(request('3'), state='OPEN', statusCheckRollup=[run_check('SUCCESS')])
        self.to_merge('3')
        self.advance()
        self.advance()
        self.assertEqual(self.states(), {'1': 'blocked', '2': 'planning', '3': 'done'})
        self.assertEqual([sid for sid, *_ in self.merges][0], '3')

    def spend(self):
        """The one fix attempt of story 1 did not repair its checks."""
        self.to_ci()
        self.checks_fail()
        self.advance()
        self.model_ends(self.newest(CI), {'outcome': 'fixed', 'summary': 'fixed the test'})

    def test_spent_fix_attempts_block_the_story_with_a_problem_and_no_question(self):
        self.spend()
        self.advance()
        note = self.assert_blocked('failed')
        self.assertEqual(note['tries'], conductfix.times(self.flow, '1', CI))
        self.assertEqual(len(note['tries']), 1)
        self.assertEqual(note['names'], ['secret-check-name'])  # the failed check only
        self.advance()
        self.assertEqual((self.stage(), len(self.decisions(CI))), ('ended', 1))

    def fix_ends(self):
        """The first of three fix attempts of story 1 says `fixed`; its ref."""
        autopilot_fence.limits(self, host_retries=0, fix_retries=2)
        self.to_ci()
        self.checks_fail()
        self.advance()
        ref = self.newest(CI)
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        return ref

    def test_a_fix_whose_checks_need_the_user_blocks_the_story_with_no_new_attempt(self):
        ref = self.fix_ends()
        self.checks(run_check('CANCELLED', name='mac'))
        self.advance()
        self.assertEqual(self.decision(ref)['problem'], 'unavailable')
        self.advance()
        self.assertEqual(self.assert_blocked('unavailable')['names'], ['mac'])
        self.assertEqual(self.decisions(CI), [ref])

    def test_a_fix_whose_checks_nobody_can_read_offline_waits_and_then_merges(self):
        ref = self.fix_ends()
        began = self.ci_record()['t']
        self.answer_file.write_text('error')
        with self.network_off():
            for _ in range(3):
                self.assertIsNone(self.advance())
        self.assertEqual((self.decision(ref)['problem'], self.stage(), self.states()['1']),
                         ('lookup', 'ci', 'running'))
        self.assertEqual((self.ci_record()['t'], self.problems(), self.merges), (began, [], []))
        self.checks_pass()
        for _ in range(3):
            self.advance()
        self.assertEqual((self.states()['1'], len(self.merges), self.decisions(CI)),
                         ('done', 1, [ref]))

    def test_a_story_merges_with_a_merge_state_that_the_host_did_not_compute(self):
        self.to_ci()
        self.checks(run_check('SUCCESS'), merge='unknown')
        self.advance()
        self.advance()
        self.assertEqual((self.states()['1'], len(self.merges)), ('done', 1))

    def test_a_network_that_stays_off_blocks_the_story_after_network_wait(self):
        self.to_ci()
        tick = self.clock()
        self.answer_file.write_text('error')
        with self.network_off():
            for _ in range(3):
                self.assertIsNone(self.advance())
                tick(20)
            self.assertEqual((self.states()['1'], self.problems()), ('running', []))
            self.assertIsNone(self.advance())
        self.assert_blocked(ciwait.NO_NETWORK)

    def test_a_kill_after_the_spent_attempts_blocks_the_story_in_the_next_pass(self):
        self.spend()
        with mock.patch.object(conductend, 'block', side_effect=Killed), \
                self.assertRaises(Killed):
            self.advance()
        self.assertTrue(self.cycle(CI)['exhausted'])
        self.assertEqual(self.states()['1'], 'running')
        self.restart()
        self.advance()
        self.assert_blocked('failed')
        self.assertEqual(len(self.decisions(CI)), 1)


class LastLook(EpicHead):
    """Each story ended: one more read of the checks of a story with no proof, before the gate."""

    CHECK = {'try': 3, 'queued': None, 'counted': ['x'], 'intent': None, 'refused': False,
             'done': False}

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, host_retries=0)
        self.no_ci_wait()
        self.to_ci()
        self.set_done(self.flow, '3')
        for session in conductend.live_sessions(self.flow):
            self.end(session)
        self.checks_run()
        self.advance()
        self.assertEqual(self.states(), {'1': 'blocked', '2': 'blocked', '3': 'done'})
        self.sha = self.step_info()['published_sha']
        # the wait began long ago, and a job used its runner tries
        entry = dict(self.ci_record(), t=5, jobs={'mac': self.CHECK})
        conductrec.update_commit(self.flow, self.sha, entry)

    def step(self):
        return self.conductor.step()

    def assert_merged_once(self):
        """Story 1 merged one time in the last look, and story 2 comes before the epic gate."""
        self.assertEqual([(sid, sha) for sid, sha, state, _ in self.merges if state != 'done'],
                         [('1', self.sha)])
        self.assertEqual((self.problems(), len(self.problems('solved'))), ([], 1))
        entry = self.ci_record()  # `ci_wait` and the runner tries did not start again
        self.assertEqual((entry['t'], entry['jobs']), (5, {'mac': self.CHECK}))
        self.assertEqual([name for name in flows.NO_PROOF if name in self.step_info()], [])
        self.assertIsNone(self.step())
        self.assertEqual((self.states()['1'], self.states()['2'], self.stage()),
                         ('done', 'planning', 'ended'))
        self.assertEqual((self.epics, self.open_questions()), ([], []))

    def test_a_proof_merges_the_story_and_its_dependents_run_before_the_gate(self):
        self.checks_pass()
        self.assertIsNone(self.step())
        self.assertEqual(self.states(), {'1': 'done', '2': 'queued', '3': 'done'})
        self.assertEqual(self.epics, [])
        self.assert_merged_once()

    def ends_with_a_draft(self):
        """The checks of the final request pass: the flow ends, and the request is a draft that lists
        story 1."""
        self.checks_pass()
        for _ in range(3):
            out = self.step()
            if out:
                break
        self.assertEqual(out, {'flow': self.flow, 'conductor': 'done'})
        self.assertEqual((flows.load_flow(self.flow)['result'], self.merges, self.epic_drafts),
                         ('incomplete', [], [True]))
        draft, text = self.final_request()
        self.assertTrue(draft)
        self.assertIn('- **story 1**: `', text)

    def test_no_proof_is_read_one_time_and_the_flow_ends_with_a_draft(self):
        lookups = self.lookups()
        self.assertIsNone(self.step())
        self.assertEqual(self.lookups(), lookups + 1)
        self.assertEqual((self.step_info()['last_look'], len(self.problems())), (True, 1))
        self.ends_with_a_draft()
        flows.set_step(self.flow, '1', 'queued')  # a story that starts again has no mark
        self.assertEqual([name for name in flows.NO_PROOF if name in self.step_info()], [])

    def test_a_kill_at_each_point_of_the_look_merges_one_time(self):
        self.checks_pass()
        for point, marked in (('last-look.read', None), ('last-look.marked', True)):
            with self.subTest(point=point):
                def crash(name):
                    if name == point:
                        raise Killed
                with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
                    self.step()
                self.restart()
                self.assertEqual((self.step_info().get('last_look'), self.merges), (marked, []))
                self.assertEqual(self.ci_record()['result'], 'passed')
        self.answer_file.write_text('error')  # the mark is there: no new read is necessary
        lookups = self.lookups()
        self.step()
        self.assertEqual(self.lookups(), lookups)
        self.assert_merged_once()

    def test_a_kill_after_the_merge_still_solves_the_problem(self):
        self.checks_pass()
        with mock.patch.object(retry, 'solved', side_effect=Killed), self.assertRaises(Killed):
            self.step()
        self.assertEqual((self.states()['1'], len(self.problems())), ('done', 1))
        self.restart()
        self.edit_step('2', state='failed')  # no other story is left, so the look comes again
        for _ in range(3):
            self.step()
        self.assertEqual((self.problems(), len(self.problems('solved'))), ([], 1))
        self.assertEqual(len([s for _, _, s, _ in self.merges if s != 'done']), 1)

    def test_a_look_with_no_network_gets_no_mark_and_holds_the_gate(self):
        self.answer_file.write_text('error')
        with self.network_off():
            for _ in range(2):
                self.assertIsNone(self.step())
        self.assertEqual((self.step_info().get('last_look'), self.epics, self.merges),
                         (None, [], []))
        self.assertEqual(self.record()['state'], 'waiting')
        self.checks_pass()
        self.step()
        self.assert_merged_once()

    def test_a_network_that_stays_off_does_not_hold_the_gate_for_ever(self):
        tick = self.clock()
        self.answer_file.write_text('error')
        with self.network_off():
            for _ in range(3):
                self.assertIsNone(self.step())
                tick(20)
            self.assertIsNone(self.step())
        self.assertTrue(self.step_info()['last_look'])
        self.ends_with_a_draft()

    def test_a_look_with_no_network_reads_the_host_one_time_in_each_poll(self):
        self.answer_file.write_text('error')
        lookups = self.lookups()
        with self.network_off(), mock.patch.object(ciwait, 'POLL_S', 3600):
            for _ in range(3):
                self.assertIsNone(self.step())
        self.assertEqual((self.lookups(), self.epics), (lookups + 1, []))

    def test_a_commit_that_the_user_pushed_does_not_hold_the_gate(self):
        limits = retry.ci_limits
        self.host_has(request('1'), headRefOid=commit_of('1', 77))
        entry = dict(self.ci_record(), t=common.now())  # the wait is not over
        conductrec.update_commit(self.flow, self.sha, entry)
        with mock.patch.object(retry, 'ci_limits', lambda flow: limits(flow)._replace(wait=9999)):
            self.assertIsNone(self.step())
        self.assertEqual((self.ci_record()['result'], self.states()['1']), ('unfinished', 'blocked'))
        self.ends_with_a_draft()

    def test_a_late_merge_that_did_not_end_holds_the_gate_and_runs_again(self):
        def merging():
            self.edit_step('1', state='merging', merging_sha=self.sha)  # as `design merge` does
            raise flows.FlowError('the push failed')

        def changed():
            raise epicmerge.CommitChanged('another commit')
        for fail, offline, state, stage in (
                (changed, False, 'blocked', 'ended'),
                (lambda: common.die('git push failed'), True, 'blocked', 'ended'),
                (merging, False, 'merging', 'merge')):
            with self.subTest(state=state, offline=offline):
                self.checks_pass()
                self.merge_results = [fail]
                with self.network_off() if offline else contextlib.nullcontext():
                    self.assertIsNone(self.step())
                step = self.step_info()
                self.assertEqual((step['state'], self.stage(), self.epics), (state, stage, []))
                if state == 'blocked':
                    self.assertEqual(step['no_proof'], self.sha)
                self.assertEqual(len(self.problems()), 1)  # no second problem
        self.assertIsNone(self.step())
        self.assertEqual((self.states()['1'], self.epics, self.open_questions()), ('done', [], []))

    def test_a_late_merge_with_a_conflict_goes_to_its_fix_cycle(self):
        self.checks_pass()
        self.conflicts['1'] = FILES
        self.assertIsNone(self.step())
        self.assertEqual((self.stage(), self.step_info()['conflicts']), ('merge', FILES))
        self.assertIsNone(self.step())
        self.assertEqual((len(self.decisions(MERGE)), self.epics), (1, []))

    def test_a_refused_late_merge_writes_its_problem_and_asks_nothing(self):
        def refuse():
            raise flows.FlowError('secret-reason')
        self.checks_pass()
        self.merge_results = [refuse]
        self.step()
        step = self.step_info()
        self.assertEqual((step['state'], step.get('no_proof'), self.stage()),
                         ('blocked', None, 'ended'))
        [note] = self.problems()
        self.assertEqual(note['what'], conductasks.WITH_NO_PROOF['refused'][0])
        self.assertNotIn('secret-reason', json.dumps([note, step]))
        self.assertEqual((self.open_questions(), len(self.merges)), ([], 1))


class Merges(EndCase):
    """The stage `merge`: the merge, its conflict and the cleanup of a merged story."""

    def conflict(self):
        """The merge of story 1 stopped on a conflict: its first decision runs; its ref."""
        self.to_merge()
        self.conflicts['1'] = FILES
        self.assertIsNone(self.advance())
        self.assertEqual((self.stage(), self.states()['1'], len(self.merges)),
                         ('merge', 'blocked', 1))
        return self.newest(MERGE)

    def model_merges(self):
        """The user merges the story by hand while the model runs: `AP design merge`. The live
        session keeps the story worktree."""
        self.kept = ['a live session works in it']
        with decide.in_folder(self.worktree('1')):
            publish.publish_run(mock.Mock(step='1', session=self.story()['run_session']))
        epicmerge.merge_step(self.flow, '1')
        self.assertEqual(self.states()['1'], 'done')

    def test_a_conflict_goes_on_when_the_epic_has_an_early_draft_request(self):
        self.only_story_1()
        self.edit_flow_json(self.flow, epic={**EPIC, 'pr': EPIC_PR, 'published_at': 1})
        ref = self.conflict()
        info = flows.load_flow(self.flow)
        # the watchdog starts a lost conductor again
        self.assertIsNotNone(conductrec.pending(self.flow, flowdone.flow_finished(info), info))
        qid = self.model_asks_user(MERGE)
        self.restart()
        self.choose(qid, 'Ours')
        self.advance()
        self.assertEqual(len(self.decisions(MERGE)), 2)
        self.model_merges()
        self.kept = []
        self.model_ends(self.newest(MERGE), {'outcome': 'fixed', 'summary': 'merged'})
        self.conductor.step()
        self.assertEqual((self.states()['1'], self.stage()), ('done', 'ended'))
        self.assertNotEqual(self.newest(MERGE), ref)

    def test_a_story_merge_waits_for_the_merge_of_the_base_with_no_question(self):
        self.to_merge()

        def refused():  # the base merge opened after the check of this pass
            raise openmerge.MergeWaits('the base goes first')
        self.merge_results = [refused]
        self.assertIsNone(self.advance())
        with mock.patch.object(openmerge, 'base_first', return_value=True):
            self.advance()
            self.advance()
        self.assertEqual((self.stage(), len(self.merges), self.open_questions()),
                         ('merge', 1, []))
        self.assertEqual(len(self.notes(conductend.BASE_FIRST)), 1)
        self.advance()
        self.assertEqual(self.states()['1'], 'done')

    def test_a_requeue_waits_for_a_model_that_cannot_be_stopped(self):
        ref = self.conflict()
        before = self.story()
        flows.set_step(self.flow, '1', 'queued')
        with mock.patch.object(control, 'stop_session', side_effect=flows.FlowError('busy')):
            self.advance()
            self.assertEqual((self.stage(), self.states()['1']), ('merge', 'queued'))
        self.advance()  # the model is stopped: the story goes on with its done run
        after = self.story()
        self.assertIn(self.decision(ref)['session'], self.stops)
        self.assertEqual((after['stage'], after['resume'], self.states()['1']),
                         ('ran', False, 'running'))
        for key in ('plan_session', 'plan_file', 'run_session', 'superseded'):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(([sid for sid, _, _ in self.plans], len(self.runs)), (['1', '3'], 1))


class Resolutions(EndCase):
    """The model of a conflict publishes a resolution, and the conductor merges it after its checks.
    The story worktree is a real repository, and it has the epic branch too."""

    def setUp(self):
        super().setUp()
        self.ran()
        self.commit('1')
        self.tree = self.worktree('1')
        self.git(self.tree, 'branch', EPIC['branch'])
        self.edit_flow_json(self.flow, epic={**EPIC, 'worktree': str(self.tree)})

    def epic_moves(self):
        """Another story merged: a new commit on the epic branch, with no checkout."""
        ref = f"refs/heads/{EPIC['branch']}"
        new = self.git(self.tree, 'commit-tree', '-p', ref, '-m', 'another story', f'{ref}^{{tree}}')
        self.git(self.tree, 'update-ref', ref, new)

    def conflict(self):
        """The merge of story 1 stopped on a conflict: the commit that conflicted. Its decision runs."""
        self.epic_moves()
        self.conflicts['1'] = FILES
        for _ in range(4):
            if self.states()['1'] == 'blocked':
                break
            self.assertIsNone(self.advance())
        self.assertEqual((self.stage(), len(self.merges)), ('merge', 1))
        return self.step_info()['conflict_sha']

    def resolve(self, published=True):
        """The model merges the epic branch into the story branch, publishes and ends `fixed`; the
        commit. The conductor makes one pass."""
        self.git(self.tree, 'merge', '-q', '--no-ff', '--no-edit', EPIC['branch'])
        if published:
            with decide.in_folder(self.tree):
                publish.publish_run(mock.Mock(step='1', session=self.story()['run_session']))
        self.model_ends(self.newest(MERGE), {'outcome': 'fixed', 'summary': 'published'})
        self.assertIsNone(self.advance())
        return self.git(self.tree, 'rev-parse', 'HEAD')

    def merged(self):
        """The published commit of each `design merge` that was no cleanup."""
        return [sha for _, sha, state, _ in self.merges if state != 'done']

    def test_a_resolution_merges_only_after_its_checks(self):
        old = self.conflict()
        rec = self.decision(self.newest(MERGE))
        job = Path(rec['job']).read_text(encoding='utf-8')
        self.assertNotIn('design merge', job)
        self.assertIn('the driver waits for the checks of this commit', job)
        self.checks_run()
        new = self.resolve()
        self.assertEqual((self.stage(), self.story()['ci']['sha'], self.merged()), ('ci', new, [old]))
        self.advance()
        self.assertEqual((self.stage(), self.ci_record()['strict'], self.merged()),
                         ('ci', True, [old]))
        self.checks_pass()
        for _ in range(3):
            self.advance()
        self.assertEqual((self.merged(), self.states()['1'], self.stage()),
                         ([old, new], 'done', 'ended'))
        self.assertEqual((len(self.decisions(MERGE)), self.open_questions()), (1, []))

    def test_a_decision_with_no_saved_ref_comes_before_the_publish_of_a_taken_commit(self):
        old = self.conflict()
        conductrec.update_story(self.flow, '1', fix=conductfix.with_taken(self.story(), MERGE))
        with mock.patch.object(conductfix, 'save', side_effect=Killed('save')), \
                self.assertRaises(Killed):
            self.advance()  # the second decision starts
        self.restart()
        self.git(self.tree, 'merge', '-q', '--no-ff', '--no-edit', EPIC['branch'])  # it still runs
        self.assertIsNone(self.advance())
        self.assertEqual((self.stage(), self.step_info()['published_sha']), ('merge', old))
        refs = sorted(self.decisions(MERGE))
        self.assertEqual((len(refs), sorted(self.cycle(MERGE)['refs'])), (2, refs))

    def hidden_conflict(self):
        """Story 1 waits for its checks, and somebody pushed a commit to the epic branch that
        conflicts with it: (the published commit, the epic worktree, the file, the remote tip).
        The local epic branch stays behind, and the host starts no check."""
        line = self.tree / 'both.txt'
        line.write_text('the story\n')
        self.git(self.tree, 'add', line.name)
        self.git(self.tree, 'commit', '-qm', 'the story side')
        old = self.git(self.tree, 'rev-parse', 'HEAD')
        bare, other = Path(self.tmp.name) / 'host.git', Path(self.tmp.name) / 'other'
        self.git(self.tree, 'init', '-q', '--bare', str(bare))
        self.git(self.tree, 'remote', 'add', 'epic-host', str(bare))
        owner = mock.patch.object(steps, 'branch_owner', return_value=self.flow)  # in `repo`
        owner.start()
        self.addCleanup(owner.stop)
        self.git(self.tree, 'worktree', 'add', '-q', str(other), EPIC['branch'])
        (other / line.name).write_text('another story\n')
        self.git(other, 'add', line.name)
        self.git(other, 'commit', '-qm', 'the epic side')
        tip = self.git(other, 'rev-parse', 'HEAD')
        self.git(other, 'push', '-q', 'epic-host', EPIC['branch'])
        self.git(other, 'reset', '-q', '--hard', 'HEAD~1')
        self.edit_flow_json(self.flow, epic={**EPIC, 'worktree': str(other),
                                             'remote': 'epic-host'})
        self.epic_on_remote = tip
        self.edit_step('1', published_sha=old)
        self.advance()
        self.assertEqual((self.stage(), self.story()['ci']['sha']), ('ci', old))
        self.checks(merge='conflict', headRefOid=old)  # no check row: the host starts no workflow
        return old, other, line.name, tip

    def read_conflict(self, other):
        rules = cihost.Rules((), ('test',), None)
        with mock.patch.object(cihost, 'rules', return_value=rules), \
                mock.patch.object(conductpush, 'epic_remote', return_value=(
                    str(other), 'epic-host', '')):
            self.advance()

    def test_a_conflict_with_a_required_check_that_never_starts_gets_its_fix(self):
        old, other, name, tip = self.hidden_conflict()
        self.read_conflict(other)
        step = self.step_info()
        self.assertEqual((step['state'], step['conflicts'], step['conflict_sha'], self.stage()),
                         ('blocked', [name], old, 'merge'))
        self.assertEqual((self.merges, self.problems()), ([], []))
        # the fix model merges the local branch: it has the commit of the host now
        self.assertEqual(self.git(other, 'rev-parse', 'HEAD'), tip)

    def test_an_epic_worktree_that_cannot_take_the_host_commit_asks_and_starts_no_fix(self):
        _, other, _, _ = self.hidden_conflict()
        self.git(other, 'commit', '-qm', 'a local commit', '--allow-empty')
        self.read_conflict(other)
        self.assertEqual((self.step_info()['state'] == 'blocked', self.stage()), (False, 'ci'))
        self.assertEqual((self.decisions(MERGE), self.story()['ask']['why']), ([], 'merge'))

    def test_failed_checks_of_a_resolution_start_the_ci_cycle_and_no_merge(self):
        old = self.conflict()
        self.checks_fail()
        self.resolve()
        self.advance()
        self.assertEqual((self.stage(), len(self.decisions(CI)), self.merged()), ('ci', 1, [old]))

    def test_a_resolution_that_the_model_did_not_publish_goes_on_with_no_new_attempt(self):
        old = self.conflict()
        new = self.resolve(published=False)
        self.assertEqual((self.stage(), len(self.decisions(MERGE)), self.merged()),
                         ('ran', 1, [old]))
        for _ in range(5):  # the driver publishes it, waits for its checks and merges it
            self.advance()
        self.assertEqual((self.merged(), self.states()['1'], len(self.decisions(MERGE))),
                         ([old, new], 'done', 1))
        self.assertEqual(self.open_questions(), [])

    def test_a_kill_after_the_fix_waits_for_the_checks_and_merges_one_time(self):
        old = self.conflict()
        with mock.patch.object(conductend, 'recheck', side_effect=Killed('recheck')), \
                self.assertRaises(Killed):
            self.resolve()
        self.restart()
        self.assertEqual((self.stage(), self.merged()), ('merge', [old]))
        self.advance()
        self.assertEqual((self.stage(), self.merged()), ('ci', [old]))
        for _ in range(3):
            self.advance()
        self.assertEqual((len(self.merged()), self.states()['1']), (2, 'done'))

    def conflicts_again(self):
        """The epic moved on: the resolution conflicts too. It gets its own fix cycle."""
        self.conflict()
        self.conflicts['1'] = FILES
        self.resolve()
        for _ in range(3):
            self.advance()
        self.assertEqual((len(self.merged()), len(self.decisions(MERGE))), (2, 2))
        self.assertEqual(conductfix.used(self.cycle(MERGE)), 1)
        self.assertEqual(self.open_questions(), [])

    def test_a_resolution_that_conflicts_again_gets_its_own_cycle(self):
        self.conflicts_again()

    def test_a_remote_with_no_host_merges_the_resolution_at_once_and_a_new_conflict_too(self):
        with mock.patch.object(conductpush, 'no_host', return_value=True):
            self.conflicts_again()
            self.assertEqual(self.lookups(), 0)


class Repaired(EndCase):
    """A conflict that a push repaired (change c4): the story merges only after the checks of the
    new commit passed, or when the repository is known to have no checks. No fix cycle is open."""

    def repair(self):
        """Story 1 conflicted at its first commit and the user published a repair: (old, new)."""
        self.to_merge()
        old = self.step_info()['published_sha']
        flows.set_step(self.flow, '1', 'blocked', reason='merge conflict',
                       extra={'conflicts': FILES, 'conflict_sha': old})
        with decide.in_folder(self.worktree('1')):
            publish.publish_run(mock.Mock(step='1', session=self.story()['run_session']))
        new = self.step_info()['published_sha']
        self.assertNotEqual(old, new)
        return old, new

    def rechecked(self):
        """The pass that starts the checks of the new commit: its record; no merge ran."""
        old, new = self.repair()
        self.assertIsNone(self.advance())
        self.assertEqual((self.stage(), self.story()['ci']['sha'], self.merges), ('ci', new, []))
        self.assertEqual(len(self.notes('story 1 waits for the checks of its published commit')), 1)
        return old, new

    def merges_after_the_proof(self):
        """The check of the fix wrote the CI record of the commit. This is the proof, so the next pass
        merges the story."""
        self.assertEqual((self.stage(), self.ci_record()['strict'], self.merges),
                         ('merge', True, []))
        self.advance()
        self.assertEqual((len(self.merges), self.states()['1']), (1, 'done'))

    def test_a_repaired_conflict_waits_for_the_checks_of_its_new_commit_and_then_merges(self):
        _, new = self.rechecked()
        self.checks_run()
        self.advance()
        self.assertEqual((self.stage(), self.merges), ('ci', []))  # the checks run: it waits
        self.checks_pass()
        self.advance()
        self.assertEqual((self.stage(), self.merges), ('merge', []))
        self.advance()
        self.assertEqual([(sid, sha, state) for sid, sha, state, _ in self.merges],
                         [('1', new, 'blocked')])  # the checked commit, once
        self.assertEqual(self.states()['1'], 'done')
        self.assertEqual(self.decisions(MERGE), [])  # no fix model: the push repaired it

    def test_failed_checks_of_the_new_commit_start_the_ci_failed_cycle_and_no_merge(self):
        self.rechecked()
        self.checks_fail()
        self.assertIsNone(self.advance())
        self.assertEqual((self.stage(), len(self.decisions(CI)), self.merges), ('ci', 1, []))
        ref = self.newest(CI)
        with decide.in_folder(self.worktree('1')):  # the model fixes the test and publishes it
            publish.publish_run(mock.Mock(step='1', session=self.story()['run_session']))
        self.checks_pass()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.advance()
        self.assertEqual((self.stage(), self.merges), ('merge', []))
        self.merges_after_the_proof()

    def test_the_checks_of_a_fix_of_a_repaired_conflict_read_a_none_strict_too(self):
        self.rechecked()
        self.checks_fail()
        self.advance()
        ref = self.newest(CI)
        with decide.in_folder(self.worktree('1')):  # the model fixes the test and publishes it
            publish.publish_run(mock.Mock(step='1', session=self.story()['run_session']))
        self.checks(merge='unknown')  # the host runs no checks of the fix yet, and no merge state
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.advance()
        self.assertEqual((self.decision(ref)['state'], self.stage(), self.merges),
                         ('checking', 'ci', []))
        self.checks(merge='clean')
        self.advance()
        self.assertEqual((self.decision(ref)['state'], self.stage()), ('settled', 'merge'))
        self.merges_after_the_proof()

    def test_a_none_with_no_merge_state_is_no_checks_only_once_the_host_says_clean(self):
        _, new = self.rechecked()
        self.checks(merge='unknown')  # the host runs no checks: no request, or no merge state yet
        for _ in range(3):
            self.assertIsNone(self.advance())
            self.assertEqual((self.stage(), self.merges), ('ci', []))
        self.assertEqual(self.ci_record()['errors'], 3)
        self.checks(merge='clean')
        self.advance()
        self.assertEqual((self.stage(), self.ci_record()['result']), ('merge', 'none'))
        self.advance()
        self.assertEqual([(sid, sha) for sid, sha, _, _ in self.merges], [('1', new)])

    def test_a_requeued_story_with_a_restored_conflict_waits_for_new_checks_strict(self):
        old, new = self.repair()
        flows.set_step(self.flow, '1', 'blocked', reason='the timer')
        self.assertFalse(conductend.conflicted(self.step_info()))
        flows.set_step(self.flow, '1', 'queued')
        for state in ('queued', 'running'):
            with self.subTest(state=state):
                conductrec.update(self.flow, commits={})  # no result of the commit is known
                with flows.edit_flow(self.flow) as info:
                    info['steps']['1']['state'] = state
                conductrec.update_story(self.flow, '1', stage='merge',
                                        ci=conductci.new(request('1'), old))

                def stage(run):
                    info = flows.load_flow(self.flow)
                    self.assertIsNone(run(self.conductor, '1', info['steps']['1'], self.story(),
                                          info))
                    return self.stage(), self.merges
                self.assertEqual(stage(conductend.merge_stage), ('ci', []))  # no merge
                self.assertEqual(self.story()['ci']['sha'], new)
                self.checks(merge='unknown')  # the host runs no checks and knows no merge state
                self.assertEqual(stage(conductend.ci_stage), ('ci', []))
                self.checks(merge='clean')
                self.assertEqual(stage(conductend.ci_stage), ('merge', []))
        self.advance()
        self.assertEqual([(sid, sha, state) for sid, sha, state, _ in self.merges],
                         [('1', new, 'running')])
        self.assertEqual(self.states()['1'], 'done')

    def test_a_killed_merge_of_the_conflicted_commit_goes_on_with_no_fix(self):
        """The epic had the commit that conflicted, so `design merge` began (`merging`). After a
        kill, a remote that Git cannot read starts no fix model."""
        self.to_merge()
        sha = self.step_info()['published_sha']
        with flows.edit_flow(self.flow) as info:
            info['steps']['1'].update(state='merging', merging_sha=sha, conflicts=FILES,
                                      conflict_sha=sha)
        with mock.patch.object(conductpush, 'in_epic', return_value=False):
            self.advance()
        self.assertEqual((self.states()['1'], len(self.merges), self.decisions(MERGE)),
                         ('done', 1, []))

    def test_a_repaired_conflict_with_no_proof_ends_the_stories(self):
        self.rechecked()
        self.only_story_1()
        self.checks(merge='unknown')  # the host never says it
        autopilot_fence.limits(self, decision_retry_delay='0s', host_retries=1)  # also a live wait
        self.advance()
        self.assertEqual(self.states()['1'], 'blocked')
        self.assertNotIn('no_proof', self.step_info())
        self.advance()
        step = self.step_info()
        self.assertEqual((step['no_proof'], self.ci_record()['result'], self.merges),
                         (step['published_sha'], 'unknown', []))
        self.assertEqual([k for k in ('conflicts', 'conflict_sha') if k in step], [])
        self.assertTrue(conductend.all_ended(flows.load_flow(self.flow), self.record()))
        self.assertTrue(self.ci_record()['strict'])  # a later read needs a known merge state too
        self.assertEqual((self.open_questions(), len(self.problems())), ([], 1))
        self.conductor.step()  # the last look: `none` still needs a known merge state
        self.assertEqual((self.ci_record()['result'], self.merges), ('unknown', []))

    def test_a_host_that_still_says_conflict_sends_the_story_to_the_merge_that_finds_it(self):
        _, new = self.rechecked()
        self.checks(merge='conflict')  # the host runs no checks for a request with a conflict
        self.advance()
        self.assertEqual((self.stage(), self.ci_record()['merge']), ('merge', 'conflict'))
        self.conflicts['1'] = FILES  # `design merge` finds the conflict of the new commit
        self.advance()
        self.assertEqual([sha for _, sha, _, _ in self.merges], [new])
        step = self.step_info()
        self.assertEqual((step['state'], step['conflict_sha']), ('blocked', new))
        self.assertEqual(len(self.decisions(MERGE)), 1)  # the present path: the fix cycle

    def test_a_kill_between_the_answer_and_the_recheck_gives_one_merge_later(self):
        self.repair()
        conductend.ask(self.conductor, '1', MERGE)  # the limit question of the fix cycle
        self.answer(self.asked(MERGE), TRY_AGAIN)
        self.advance()  # the answer: a new fix cycle, no question
        self.assertEqual((self.stage(), self.story()['ask'], self.merges), ('merge', None, []))
        with mock.patch.object(conductend, 'recheck', side_effect=Killed('recheck')), \
                self.assertRaises(Killed):
            self.advance()  # the kill comes before the write of the new record
        self.restart()
        for _ in range(4):  # the recheck, the lookup, the stage, the merge
            self.advance()
        self.assertEqual((len(self.merges), self.states()['1']), (1, 'done'))
        self.advance()
        self.assertEqual(len(self.merges), 1)  # a done story merges no more

    def test_a_kill_after_the_recheck_write_does_not_check_or_merge_twice(self):
        _, new = self.repair()
        real = conductend.recheck

        def killed(*args, **kwargs):
            real(*args, **kwargs)
            raise Killed('recheck')
        with mock.patch.object(conductend, 'recheck', killed), self.assertRaises(Killed):
            self.advance()
        self.restart()
        self.assertEqual((self.stage(), self.story()['ci']['sha']), ('ci', new))  # one write
        for _ in range(2):
            self.advance()
        self.assertEqual((len(self.merges), self.states()['1']), (1, 'done'))

    def test_a_merge_that_the_user_made_on_the_host_keeps_its_path(self):
        _, new = self.repair()
        lookups = self.lookups()
        with mock.patch.object(conductpush, 'in_epic', return_value=True):
            self.advance()
        self.assertEqual([sha for _, sha, _, _ in self.merges], [new])  # at once: no new checks
        self.assertEqual((self.states()['1'], self.lookups()), ('done', lookups))

    def test_a_story_that_the_job_of_an_older_driver_merged_keeps_its_path(self):
        self.to_merge()
        self.conflicts['1'] = FILES
        self.assertIsNone(self.advance())
        lookups = self.lookups()
        with decide.in_folder(self.worktree('1')):  # its job still names `design merge`
            publish.publish_run(mock.Mock(step='1', session=self.story()['run_session']))
        epicmerge.merge_step(self.flow, '1')
        self.model_ends(self.newest(MERGE), {'outcome': 'fixed', 'summary': 'merged'})
        self.step()
        self.assertEqual((self.states()['1'], self.stage(), self.lookups()),
                         ('done', 'ended', lookups))  # no checks of the merge commit are read


class Report(EpicHead):
    """The final report names each check of the published commits."""

    def shown(self):
        """The rows of the report data, and the lines of the terminal report."""
        data = report.report_data(self.flow)
        text = termreport.render(data, flows.load_flow(self.flow))
        _, _, section = text.partition('\n**Checks:**\n\n')
        return ([(row['story'], row['name'], row['state'], row['required'])
                 for row in data['checks']], section.split('\n\n', 1)[0].splitlines()[2:])

    def test_a_skipped_check_of_a_story_and_of_the_final_request_is_in_the_report(self):
        self.to_ci()
        self.checks(run_check('SKIPPED', name='build'), run_check('SUCCESS', name='unit'),
                    run_check('SKIPPED', name='docs', required=False))
        self.advance()
        self.assertEqual(self.stage(), 'merge')
        self.others_merged()
        self.checks(run_check('SUCCESS', name='unit'),
                    run_check('SKIPPED', name='e2e\x1b[31m', required=False))
        ends = (self.conductor.step() for _ in range(5))
        self.assertEqual(next(filter(None, ends)), {'flow': self.flow, 'conductor': 'done'})
        rows, lines = self.shown()
        self.assertEqual(rows, [('1', 'unit', 'passed', True), ('1', 'build', 'skipped', True),
                                ('1', 'docs', 'skipped', False), ('epic', 'unit', 'passed', True),
                                ('epic', 'e2e?[31m', 'skipped', False)])
        self.assertEqual(lines, ['| Story 1 | unit | passed | yes |',
                                 '| Story 1 | build | skipped | yes |',
                                 '| Story 1 | docs | skipped | no |',
                                 '| Epic | unit | passed | yes |',
                                 r'| Epic | e2e?\[31m | skipped | no |'])

    def test_a_check_that_blocks_its_story_is_in_the_report(self):
        self.no_ci_wait()
        self.to_ci()
        self.checks(run_check(status='IN_PROGRESS', name='mac'), run_check('SUCCESS'))
        self.advance()
        self.assertEqual(self.states()['1'], 'blocked')
        self.assertEqual(self.shown(), (
            [('1', 'secret-check-name', 'passed', True), ('1', 'mac', 'unfinished', True)],
            ['| Story 1 | secret-check-name | passed | yes |',
             '| Story 1 | mac | did not end | yes |']))


class Kills(EpicHead):
    """A kill in each end stage: the next conductor does no publish, merge, decision or epic
    publish a second time. The kill is a `BaseException`, so no code of the driver catches it."""

    def killed_after(self, target, name):
        """One pass in which target.name does its whole effect, and the kill comes before its
        caller writes the result into the record; then a new conductor."""
        real = getattr(target, name)

        def call(*args, **kwargs):
            real(*args, **kwargs)
            raise Killed(name)
        with mock.patch.object(target, name, call), self.assertRaises(Killed):
            self.step()
        self.restart()

    def test_a_kill_in_the_epic_publish_with_a_live_session_opens_one_request(self):
        self.to_merge()
        self.others_merged()
        live = self.session('20261210-230000-run-live', 'run', '3', self.repo)
        self.step()
        self.killed_after(steps, 'publish_epic')
        self.assertEqual((self.stage(), self.epic_fields()), ('ended', {'pr': None, 'ask': None}))  # no pr, no question
        self.assertEqual(flows.load_flow(self.flow)['state'], 'active')
        self.assertIsNone(self.step())  # the request is open: only the end of the flow is left
        self.end(live)
        self.assertEqual(self.step(), {'flow': self.flow, 'conductor': 'done'})
        self.assertEqual((len(self.epics), self.epic_fields()), (1, {'pr': EPIC_PR, 'ask': None}))


class NewerRun(EndCase):
    """A newer run of the story replaces the work of the end stages."""

    def test_a_fix_whose_checks_still_run_does_not_hold_the_new_run(self):
        self.to_ci()
        self.checks_fail()
        self.advance()
        ref = self.newest(CI)
        self.checks_run()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.advance()
        self.assertEqual(self.decision(ref)['state'], 'checking')
        new = self.resume(self.story()['run_session'], 'run')
        self.advance()
        self.assertEqual((self.stage(), self.story()['run_session'], self.stops), ('run', new, []))

    def test_a_new_run_ends_the_cycle_of_a_taken_commit_and_keeps_the_progress(self):
        self.to_ci()
        self.checks_fail()
        self.advance()
        ref, progress = self.newest(CI), self.story()['progress']
        self.assertEqual(progress['publish']['sha'], self.step_info()['published_sha'])
        conductrec.update_story(self.flow, '1', stage='ran', ci=None,
                                fix=conductfix.with_taken(self.story(), CI))
        self.resume(self.story()['run_session'], 'run')
        self.advance()
        entry = self.cycle(CI)
        self.assertEqual((self.stage(), entry['taken'], entry['base'], entry['refs']),
                         ('run', None, 1, [ref]))
        self.assertEqual(self.story()['progress'], progress)


class Epic(EpicHead):
    """The epic pull request after the last merge, and the end of the flow."""

    def last_story(self):
        """Story 1 can merge, and the other stories are merged: each session ended."""
        self.to_merge()
        self.others_merged()

    def live(self):
        """A session of the flow that still runs: `flowdone.close` refuses."""
        return self.session('20261210-230000-run-live', 'run', '3', self.repo)

    def step(self):
        return self.conductor.step()

    def merge_last(self):
        """The merge of the last story, then the pass that ends it and publishes the epic."""
        self.assertIsNone(self.step())
        self.assertEqual((self.states()['1'], self.epics), ('done', []))
        return self.step()

    def flow_state(self):
        return flows.load_flow(self.flow)['state']

    def is_done(self, out):
        self.assertEqual(out, {'flow': self.flow, 'conductor': 'done'})
        self.assertEqual((self.record()['state'], self.flow_state()), ('done', 'done'))
        self.assertEqual(self.open_questions(), [])

    def goes_on(self):
        """The record and the flow are open, and the watchdog starts a lost conductor again."""
        info = flows.load_flow(self.flow)
        self.assertEqual((self.record()['state'], info['state']), ('running', 'active'))
        self.assertIsNotNone(conductrec.pending(self.flow, flowdone.flow_finished(info), info))

    def epic_asked(self, why):
        """The open question of the epic step, with its recommended option: it is in the field `epic`,
        not in `ask`."""
        rec = self.record()
        self.assertEqual((rec['epic']['ask']['why'], rec['ask']), (why, None))
        [q] = self.open_questions()
        self.assertEqual((q['qid'], q['from'], q['decision'], q['question']),
                         (rec['epic']['ask']['qid'], 'driver', 'recovery',
                          conductasks.epic_text(why, self.flow)))
        options, _, number = conductasks.EPIC_ASKS[why]
        self.assertEqual(q['options'], options)
        self.assertEqual((q['recommend'] or {}).get('summary'), number and options[number - 1])
        self.goes_on()
        return q

    def refused(self):
        raise flows.FlowError('the base branch secret-base is not on origin')

    def test_a_refused_publish_asks_and_try_again_publishes_again(self):
        self.last_story()
        self.epic_results = [self.refused, lambda: common.die('a lock is held')]
        self.assertIsNone(self.merge_last())
        q = self.epic_asked('epic-publish')
        self.assertEqual(q['context'].pop('error'), 'the base branch secret-base is not on origin')
        self.assertNotIn('secret-base', json.dumps(q))  # each other text is fixed
        self.assertIsNone(self.record()['epic']['pr'])
        self.assertIsNone(self.step())
        self.assertEqual(len(self.epics), 1)  # it waits
        self.answer(q, TRY_AGAIN)
        self.assertIsNone(self.step())
        self.assertIsNone(self.record()['epic']['ask'])
        self.assertIsNone(self.step())
        self.answer(self.epic_asked('epic-publish'), TRY_AGAIN)
        self.step()
        self.assertIsNone(self.step())  # the publish: the gate reads the final request next time
        self.is_done(self.step())
        self.assertEqual(len(self.epics), 3)
        self.assertIn('secret-base',
                      self.notes('the conductor could not publish the epic')[0]['reason'])

    def refused_epic(self):
        """The publish of the epic is refused: the question of the epic step."""
        self.last_story()
        self.epic_results = [self.refused] * 3
        self.assertIsNone(self.merge_last())
        return self.epic_asked('epic-publish')

    def ends_incomplete(self, passes=4):
        """The next passes end the flow with no result, and no question is open."""
        for _ in range(passes):
            out = self.step()
            if out:
                break
        self.is_done(out)
        self.assertEqual(flows.load_flow(self.flow)['result'], 'incomplete')
        self.assertEqual([found['subject'] for found in retry.problems(self.flow).values()
                          if found['state'] == retry.OPEN], ['epic'])  # one problem

    def test_a_timer_takes_try_again_one_time_and_then_the_flow_ends_with_one_problem(self):
        q = self.refused_epic()
        timer_answer(self.flow, q['qid'])
        self.assertIsNone(self.step())  # `Try again`
        self.assertIsNone(self.record()['epic']['ask'])
        self.assertIsNone(self.step())  # the same refusal: no second question
        self.assertEqual((len(self.epics), self.open_questions()), (2, []))
        self.ends_incomplete()
        [problem] = [found for found in retry.problems(self.flow).values()
                     if found['state'] == retry.OPEN]
        self.assertIn('epic/digest did not end: the base branch secret-base', problem['what'])
        self.assertIn(f'AP design publish --flow {self.flow}', problem['action'])

    def test_a_timer_that_takes_try_again_and_a_publish_that_works_keep_a_normal_request(self):
        q = self.refused_epic()
        self.epic_results = []
        timer_answer(self.flow, q['qid'])
        for _ in range(5):
            out = self.step()
            if out:
                break
        self.is_done(out)
        self.assertEqual((flows.load_flow(self.flow)['result'], self.epic_drafts, self.final_writes),
                         ('complete', [False, False], []))

    def test_no_request_tool_ends_the_flow_with_no_request_after_the_timer(self):
        self.last_story()
        self.has_gh = False
        self.assertIsNone(self.merge_last())
        timer_answer(self.flow, self.epic_asked('epic-no-pr')['qid'])
        self.ends_incomplete()
        self.assertEqual(len(self.epics), 1)

    def test_a_free_reply_is_try_again_and_the_stop_answer_of_the_user_stops_the_flow(self):
        q = self.refused_epic()
        questions.answer(q['qid'], text='I pushed the base branch')
        self.assertIsNone(self.step())
        self.assertIsNone(self.record()['epic']['ask'])  # `Try again`: the publish runs again
        self.assertIsNone(self.step())
        q = self.epic_asked('epic-publish')
        self.answer(q, STOP_FLOW)  # the user
        self.assertEqual(self.step()['conductor'], 'stopped')

    def test_an_old_question_that_the_timer_answered_ends_the_flow_with_no_result(self):
        self.last_story()
        old = questions.add(self.flow, 'driver', conductasks.epic_text('epic-publish', self.flow),
                            'design publish was refused', 'recovery', kind='choice',
                            options=[STOP_FLOW, TRY_AGAIN], recommend=1)  # an older version
        self.epic_results = [self.refused] * 3
        self.assertIsNone(self.merge_last())
        self.assertEqual(self.record()['epic']['ask']['qid'], old['qid'])  # the same question
        timer_answer(self.flow, old['qid'])
        self.assertIsNone(self.step())  # the timer stops nothing
        self.ends_incomplete()  # the refused publish has a problem: no second one


if __name__ == '__main__':
    unittest.main()

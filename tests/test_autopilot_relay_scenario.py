"""The scenario of the relay: one chat takes an epic flow and a SIMPLE flow, which run at the same time,
from their tasks to their reports with `AP` commands only.

    chat (`Chat`) ── AP flow start · question add · flow kind ──► two real conductors
        ▲  └──────── AP question shown · question answer ───────► queue ◄─┘  │ sessions, models
        └─────────── AP flow next · report · mark-reported ◄──── records ◄───┘
    owner (`merge`) ── merges the two requests on the fake host, after both flows are `done`

`Chat` does what `orchestrator.md` and `report.md` tell the chat, and nothing else: it runs a command,
keeps the text for the user, and gives the reply of the user to the driver. It takes the question ids and
the commands of the report from the text of the driver. The test is the user: it knows the shown text only.

The conductors, the sessions and the decision models are real processes, and Git is real, with a bare
remote. The runner, the models, `gh` and `ssh` are the fakes of test_autopilot_epic_scenario and
test_autopilot_simple_scenario. The two flows share the runner (RUNNER) and the host. Both conductors
write the same file of requests, so each `gh` waits for the other one (HOST).

Both flows start in one checkout before a session writes a file, so each one sees the epic and the plan
as new files. The epic waits for the answer to its start question and the SIMPLE flow for the answer to
its implement question. Each order of the two answers has its test: a flow takes its own document only,
and the document of the other flow stays in the checkout. The SIMPLE flow ends first in both.

It starts real processes and makes real repositories, so the file is in INTEGRATION of
scripts/run_tests.py.
"""
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    busstore, common, conductrec, epicexplain, flowdone, flows, flowtext, simpleexplain, watchdog)
from test_autopilot_conductor_end_git import CHECKED_GH, lines  # noqa: E402
import test_autopilot_epic_scenario as epic  # noqa: E402  (a module import: no test runs twice)
from test_autopilot_flows import DESIGN, DRIVER, git  # noqa: E402
import test_autopilot_simple_scenario as simple  # noqa: E402  (a module import: no test twice)
from test_autopilot_steps import EPIC, request_tool  # noqa: E402

START, IMPLEMENT = epicexplain.QUESTION, simpleexplain.QUESTION
EPIC_DRAFT, PLAN_DRAFT = epic.DRAFTS
TRIAGE = 'One story or an epic?'
KINDS = {'simple': 'One story: one plan, one run, one pull request',
         'complex': 'An epic: a design with stories, each with its own plan and pull request'}
# what the chat can run: `side` and `change` work is not in this scenario
COMMANDS = {'flow start', 'question add', 'question shown', 'question answer', 'flow kind', 'flow next',
            'report', 'mark-reported', 'flow cleanup'}
LAST = 'CoreAI connects them.'
DIAGRAM = '\n\n```\nservice ─► store\n```\n**Note:** each service has one store.'
EPIC_TEXT = epic.many_text(2, 1).replace(LAST, LAST + DIAGRAM).replace(  # story 2 depends on story 1
    '- **Done when:** part', '- Write the module of the part.\n- **Done when:** part')
CONTEXT = '- The reader is in `src/reader.py`. It has no store today.'
AFTER = '- Look at the memory of the reader after one day.'
PLAN_TEXT = (simple.PLAN_TEXT.replace('### Task 1', f'## Context\n\n{CONTEXT}\n\n### Task 1')
             + f'\n## Post-Completion\n\n{AFTER}\n')
RUNNER = f'''\
import re, sys
args = [a for a in sys.argv[1:] if a != '--no-color']
of_epic = args[0] == '--design' or re.search(r'\\bstory[- ]\\d', ' '.join(args[:2]), re.I)
exec({epic.runner_for(EPIC_TEXT)!a} if of_epic
     else {simple.RUNNER.replace(repr(simple.PLAN_TEXT), repr(PLAN_TEXT))!a})
'''
HOST = '''\
import atexit, os, time
lock = os.environ['FAKE_PR_STATE'] + '.lock'
while True:
    try:
        os.mkdir(lock)
        break
    except OSError:
        time.sleep(0.02)
atexit.register(os.rmdir, lock)
''' + CHECKED_GH
# the parts of the explanation of each question, from the epic and the plan of the runner
EXPLAINED = {
    START: (
        '# Digest platform — design\n', '\n## Goal\n\nEvery user gets their own digests.\n',
        '\n## Non-goals\n\n- No billing.\n', '\n## Today\n\nOne digest for one operator.\n',
        f'\n## Target architecture\n\nEach service owns its data in SQLite; {LAST}{DIAGRAM}\n',
        *(text for n in (1, 2) for text in (
            f') — Part {n}\n\n**What it changes:**\n\n- Write the module of the part.\n',
            f'**Why:** part {n} is missing.', f'**What you will see:** part {n}.',
            f'**Done when:** part {n} is done.')),
        '| 2 | 2 (Part 2) | wave 1 is merged |',
        '| Feed caps? | None | A feed can have each number of sources |',
        '| gRPC inside | HTTP and JSON | Reuse the contracts. | agent |',
        '\n## Risks and owner actions\n\n- Risk: ', '- Owner action: check the first digest'),
    IMPLEMENT: (
        '# Add the cache\n', f'\n## Overview\n\n{simple.GOAL}\n', f'\n## Context\n\n{CONTEXT}\n',
        ') — the store\n\n**Files:**\n- Create: `src/cache.py`\n\n- [ ] add the store (In-memory, local)\n'
        '- [ ] write tests\n', '\n## The tests\n\n', '| 1 | write tests |', '\n## The run\n\n',
        '| Which cache backend? → In-memory, local |',
        f'\n## Your actions after the run\n\n{AFTER}\n')}


class Chat:
    """The chat of the two flows. `shown`: the (id, text) of each question as the user got it, by flow and
    question. `said`: the name of each command."""

    def __init__(self, case):
        self.case, self.shown, self.said = case, {}, set()

    def ap(self, *words):
        """Run one `AP` command; what it prints."""
        self.said.add(' '.join(words[:2]) if words[0] in ('flow', 'question') else words[0])
        res = subprocess.run([sys.executable, str(DRIVER), *words], cwd=self.case.repo,
                             env=self.case.env, capture_output=True, text=True, encoding='utf-8',
                             timeout=simple.WAIT_S)
        self.case.assertEqual(res.returncode, 0, f'{words}\n{res.stdout}{res.stderr}')
        return res.stdout

    def data(self, *words):
        return json.loads(self.ap(*words).strip().splitlines()[-1])

    def start(self, kind, task):
        """(flow, pid of its conductor): the flow starts, and the user answers the triage question."""
        flow = self.data('flow', 'start', '--task', task)['flow']
        options = [word for option in KINDS.values() for word in ('--option', option)]
        qid = self.data('question', 'add', '--flow', flow, '--from', 'orchestrator', '--question',
                        TRIAGE, *options, '--recommend', '1', '--reason', 'the task has one part',
                        '--decision', 'triage')['qid']
        self.show(flow, qid)
        self.reply(flow, TRIAGE, KINDS[kind])
        out = self.data('flow', 'kind', '--flow', flow, '--kind', kind, '--reason', KINDS[kind])
        return flow, out['conductor']['pid']

    def show(self, flow, qid):
        """Relay a question to the user; its line."""
        text = self.data('question', 'shown', qid, '--nudge')['text']
        [question] = re.findall(rf'^Question {re.escape(qid)}: (.+)$', text, re.M)
        self.shown[flow, question] = qid, text
        return question

    def reply(self, flow, question, words):
        """Relay the reply of the user."""
        out = self.data('question', 'answer', self.shown[flow, question][0], '--reply', words)
        self.case.assertEqual(out['state'], 'answered', out)

    def next(self, flow):
        """One return of the watch; its text."""
        return self.ap('flow', 'next', '--flow', flow, '--timeout', '5')

    def watch(self, flow, question):
        """Watch the flow and relay each question, until the user has this one. The user accepts each
        draft that comes before it."""
        end = time.monotonic() + self.case.wait_s
        while time.monotonic() < end:
            for qid in re.findall(r'^QUESTION (\S+) ', self.next(flow), re.M):
                asked = self.show(flow, qid)
                if asked == question:
                    return
                self.case.assertIn(asked, epic.DRAFTS)
                self.reply(flow, asked, 'accept')
        self.case.fail(f'the flow {flow} did not ask {question!r}: {flows.flow_questions(flow)}')


class FlowsCase(simple.ScenarioCase):
    """More than one flow in one repository, also at the same time, on a host that merges a request.
    test_autopilot_bus_scenario uses it too."""

    wait_s = 300  # for one wait: a busy machine needs time for its processes

    def setUp(self):
        super().setUp()
        base = Path(self.tmp.name)
        request_tool(base / 'bin', 'gh', HOST)
        self.env.update(FAKE_REMOTE=str(self.remote), FAKE_CI_CALLS=str(base / 'ci.jsonl'),
                        AUTOPILOT_CI_POLL_S='0')
        self.pids = {}  # {flow: the pid of its conductor}

    def on(self, flow):
        """The helpers of the fixture read this flow now."""
        self.flow, self.pid = flow, self.pids[flow]

    def end_processes(self):
        for flow, pid in self.pids.items():  # first: a live conductor can start one more session
            if (conductrec.read(flow) or {}).get('state') not in conductrec.FINAL:
                simple.kill.stop_pid(pid)
        for flow in self.pids:
            self.on(flow)
            super().end_processes()

    def finished(self, flow):
        """Wait until the conductor of the flow ended; the URL of the final request of the flow."""
        self.on(flow)
        self.assertEqual(self.ended(), {'flow': flow, 'conductor': 'done'})
        info = self.flow_json(flow)
        self.assertEqual((info['state'], info['result']), (flows.DONE, flowdone.COMPLETE))
        return (info['epic'] if info['kind'] == 'complex' else info['publish'])['pr']

    def merge(self, *requests):
        """The owner merges these requests on the host, one after the other."""
        path, clone = Path(self.env['FAKE_PR_STATE']), Path(self.tmp.name) / 'owner'
        rows = common.read_json(path)
        git(self.repo, 'clone', '-q', '-b', self.branch, str(self.remote), str(clone))
        for url in requests:
            [row] = [row for row in rows if row['url'] == url]
            self.assertEqual((row['state'], row['draft'], row['base']), ('open', False, self.branch))
            git(clone, 'merge', '-q', '--no-ff', '--no-edit', f"origin/{row['head']}")
            row['state'] = 'merged'
        git(clone, 'push', '-q', 'origin', self.branch)
        path.write_text(json.dumps(rows), encoding='utf-8')


class TwoFlows(FlowsCase):
    runner = RUNNER

    def setUp(self):
        super().setUp()
        self.env['FAKE_NO_QUESTION'] = '1'
        self.chat = Chat(self)

    def begin(self, kind, task):
        flow, self.pids[flow] = self.chat.start(kind, task)
        return flow

    def assert_shown(self, flow, question):
        """The user got the full explanation, and then the question with its context."""
        explained, line, form = self.chat.shown[flow, question][1].partition('\n\n---\n\nQuestion ')
        self.assertTrue(line)
        for part in EXPLAINED[question]:
            with self.subTest(question=question, part=part):
                self.assertIn(part, explained)
        options = re.findall(r'^  \d\. .+\n     Effect: .+\.$', form, re.M)
        self.assertEqual(len(options), len(re.findall(r'^  \d\. ', form, re.M)))
        self.assertGreater(len(options), 1)

    def started(self):
        """What started for the flows: the sessions, the conductors, the runners and the models."""
        return (sorted(path.name for path in (self.state / 'sessions').iterdir()),
                [(rec['pid'], rec['restarts']) for rec in map(conductrec.read, self.pids)],
                len(lines(self.runs_file)), len(lines(self.model_calls)))

    def assert_bus(self, flow):
        """The message bus holds the start, the stages and the merge of each story of the epic, with the
        values of its step, and no story is live."""
        steps = self.flow_json(flow)['steps']
        self.assertEqual(sorted(steps), ['1', '2'])
        for sid, step in steps.items():
            start, *stages, end = [fact for fact in busstore.read()[0]
                                   if fact['author'] == f'{flow}/{sid}']
            self.assertEqual((start['fact'], start['stage'], {fact['fact'] for fact in stages}),
                             ('start', 'worktree', {'stage'}))
            self.assertEqual([fact['stage'] for fact in stages], ['plan', 'run', 'ran', 'ci', 'merge'])
            self.assertEqual(
                [end[name] for name in ('fact', 'result', 'branch', 'request', 'commit')],
                ['end', 'merged', step['branch'], step['pr'], step['published_sha']])
            self.assertTrue(all(end[name] for name in ('branch', 'request', 'commit')), end)
            self.assertIn(f'src/story{sid}.py', end['files'])
            self.assertNotIn(f'src/story{3 - int(sid)}.py', end['files'])  # of the other story
        self.assertEqual(busstore.live(), [])

    def documents(self):
        """The epic and the plan of the SIMPLE flow that are in the checkout now."""
        return [name for name in (DESIGN, simple.PLAN_REL) if (self.repo / name).exists()]

    def both_wait(self):
        """(the epic flow, the SIMPLE flow): each one waits for the answer that moves its document out
        of the checkout. Both started before a session wrote a file."""
        big, small = self.begin('complex', epic.TASK), self.begin('simple', simple.TASK)
        self.assertEqual(self.documents(), [])  # a session writes after the user accepted its draft
        for flow, question in ((big, START), (small, IMPLEMENT)):
            self.chat.watch(flow, question)
            self.assert_shown(flow, question)
        self.assertEqual(self.documents(), [DESIGN, simple.PLAN_REL])
        # the explanation and the question list the files that move: the epic is only a reason why a
        # branch in this checkout is not possible
        moves = re.findall(r'Files that move to the new worktree: (.+?)\.\s',
                           self.chat.shown[small, IMPLEMENT][1])
        self.assertEqual(moves, [f'`{simple.PLAN_REL}`'] * 2)
        return big, small

    def implement(self, flow):
        """The user takes a new worktree; the request of the SIMPLE flow at its end."""
        [place] = re.findall(r'^  (\d)\. Implement in a new worktree',
                             self.chat.shown[flow, IMPLEMENT][1], re.M)
        self.chat.reply(flow, IMPLEMENT, place)
        return self.finished(flow)

    def accept_plans(self, flow):
        """The user accepts the plan of story 1, which waits, and then the plan of story 2; the request
        of the epic at its end."""
        self.chat.reply(flow, PLAN_DRAFT, 'accept')
        self.chat.watch(flow, PLAN_DRAFT)
        self.chat.reply(flow, PLAN_DRAFT, 'accept')
        return self.finished(flow)

    def assert_apart(self):
        """No document is left in the checkout, and each branch has the document of its flow only."""
        self.assertEqual(self.documents(), [])
        for branch, own, other in ((EPIC, DESIGN, simple.PLAN_REL),
                                   (simple.BRANCH, simple.PLAN_REL, DESIGN)):
            with self.subTest(branch=branch):
                files = {Path(name).name for name in git(
                    self.remote, 'diff', '--name-only', f'{self.branch}...{branch}').splitlines()}
                self.assertIn(Path(own).name, files)
                self.assertNotIn(Path(other).name, files)

    def test_the_answer_to_the_implement_question_comes_first(self):
        big, small = self.both_wait()
        self.implement(small)
        self.assertEqual(self.documents(), [DESIGN])
        self.assertEqual(self.flow_json(big)['state'], 'active')
        self.chat.reply(big, START, 'yes')
        self.chat.watch(big, PLAN_DRAFT)
        self.accept_plans(big)
        self.assert_apart()

    def test_the_chat_relays_two_flows_and_the_owner_merges_their_requests(self):
        chat = self.chat
        big, small = self.both_wait()
        chat.reply(big, START, 'yes')
        chat.watch(big, PLAN_DRAFT)  # the user leaves the plan of story 1 open
        self.assertEqual(self.documents(), [simple.PLAN_REL])
        small_pr = self.implement(small)
        self.assertEqual(self.flow_json(big)['state'], 'active')
        big_pr = self.accept_plans(big)
        self.assert_apart()
        self.assert_bus(big)
        for (flow, question), (_, text) in chat.shown.items():
            with self.subTest(flow=flow, question=question):
                self.assertRegex(text, r'(?m)^What happened: .+\.\nWhy now: .+\.$')
                self.assertRegex(text, r'(?m)^No reply: .+\.$')

        # both flows are `done`: from now on, only the owner works on the requests
        started, calls = self.started(), self.gh()
        self.merge(small_pr, big_pr)
        news = chat.next(big)
        self.assertEqual(news.splitlines()[-1], flowtext.FLOW_DONE)
        [line] = re.findall(r'^REPORT: .+$', news, re.M)
        report, mark = re.findall(r'run AP (.+?)(?= ·|$)', line)
        self.assertEqual((report, mark), (f'report --flow {big} --group',
                                          f'mark-reported --flow {big} --group'))
        text = chat.ap(*shlex.split(report))
        self.assertEqual(len(re.findall('^# Autopilot report: ', text, re.M)), 2)
        for part in (epic.TASK, simple.TASK, big_pr, small_pr):
            self.assertIn(part, text)
        self.assertEqual(chat.data(*shlex.split(mark))['marked'], [big, small])
        for flow in (small, big):  # the mark is for both: no second report
            self.assertTrue(self.flow_json(flow)['reported'])
            news = chat.next(flow)
            self.assertEqual(news.splitlines()[-1], flowtext.FLOW_DONE)
            self.assertNotIn('REPORT', news)

        # nothing starts for a request after the end, also in a check of the watchdog
        self.assertEqual(self.ap('watchdog', 'run', '--once'), {'ended': watchdog.ONCE})
        self.assertEqual((self.started(), self.gh()), (started, calls))
        for flow in (small, big):  # the user says that the requests are merged
            chat.ap('flow', 'cleanup', '--flow', flow)
            self.assertEqual(self.flow_json(flow)['state'], flows.DONE)
        self.assertEqual([self.remote_sha(branch) for branch in (simple.BRANCH, EPIC)], [None, None])
        self.assertEqual(self.started(), started)
        self.assertEqual({tuple(call[:2]) for call in self.gh()[len(calls):]} - {('auth', 'status')},
                         {('pr', 'view')})
        for flow in self.pids:
            self.on(flow)
            self.assertTrue(all(common.owner_gone(*owner) for owner in self.owners()))
        self.assertEqual(chat.said, COMMANDS)


if __name__ == '__main__':
    unittest.main()

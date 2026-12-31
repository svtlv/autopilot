"""The scenario of Story 14: an epic flow goes from a task to the epic pull request on the driver,
with no subagent and no chat.

`AP flow start --kind complex --task` starts the detached conductor
(`AUTOPILOT_LAUNCH_METHOD=popen`). It runs the design session, the design check, the design-review
question, `design start`, then the plan and the run of each story, its publish, CI wait and merge,
and the epic pull request. The test is the user only: it answers the questions of the flow with
`AP question answer`. The class `NoChat` is a chat that never calls `flow next`: it answers only
the one question with no recommendation. The repository, its bare remote and the worktrees are
real Git. Only these programs are fakes:

    ralphex   `--design` asks one planner question, shows a draft, writes the epic and prints the
              result line. `--plan` of a story asks one planner question, shows a draft and writes
              the plan. A run writes the file of its story and commits. With FAKE_REPLY_STORY the
              run of that story first asks for free text and writes the answer into FAKE_REPLY
    claude    the decision model of test_autopilot_simple_scenario: it answers the planner
              question of each session with its choice 2
    gh        keeps the requests in a file. Its check compiles each Python file of src/ in the
              pushed commit (test_autopilot_conductor_end_git)
    ssh       serves the bare remote for `git@github.com:o/r.git` (the fixture EpicRepo)

The classes `LargerThanTheOldLimit` and `OneStorySpendsItsStarts` test the budget of Story 14 (the
decision starts for each story). The runner then also runs its plan review (FAKE_PLAN_REVIEW: the
reviewer pick and the findings question), and the decision model answers both. An epic of 14
stories with three prompts each needs 42 starts, more than the old limit of 30 for the whole flow,
and ends `done` with no question for the user. In the other case, the old decision records of one
story use up its 30 starts: the driver starts no model for its prompts, and the other stories
change nothing.

Note: no program of this computer with the name gh, glab, claude, codex or agrouter is on the PATH
of these tests (`tool_path`, `autopilot_route.path_without_router`). The fence turns the end stages
off; `ScenarioCase` turns them on again and keeps `AUTOPILOT_DESIGN=1`.

The SIMPLE flow has the same two tests in test_autopilot_simple_scenario. The kills of a conductor
are in test_autopilot_conductor_kill. This file starts real processes and makes real repositories,
so it is in INTEGRATION of scripts/run_tests.py.
"""
from collections import Counter
from pathlib import Path
import re
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductrec, decide, decidebudget, epicexplain, finalpr, flowdone, flows, retry)
from test_autopilot_conductor_end_git import CHECKED_GH, lines  # noqa: E402
from test_autopilot_design import COMPLETE  # noqa: E402
from test_autopilot_flows import DESIGN, git  # noqa: E402
import test_autopilot_simple_scenario as simple  # noqa: E402  (a module import: no test twice)
from test_autopilot_steps import EPIC, request_tool  # noqa: E402

STARTS = 1 + retry.SHIPPED['decision']['retries']  # the starts of one decision by default
STORY_STARTS = retry.DEFAULTS[retry.STORY_STARTS]

TASK = 'build the digest platform'
FLOW_S = 600  # for the whole flow: three stories with their sessions, decisions and merges
MANY_S = 900  # for the epic of 14 stories
SLOW_TIMER_S = 20  # a question timer that leaves a busy machine the time to start the decision
STORIES = ('1', '2', '3')
DRAFTS = ('Accept the epic draft?', 'Accept the plan draft?')
# three stories: 2 depends on 1, and 3 runs beside 1. The design store comes from the answer of the
# decision model to the planner question of the design session
EPIC_TEXT = re.sub(r'### Story 1 .*?(?=## 5\.)', '''### Story 1 — Crawler catalog
**Depends on:** none
**Why:** a new channel needs a config change today.
**Owner sees:** a new channel joins without a restart.

- **Done when:** the crawler reads its channels from the database.

### Story 2 — Digest setups
**Depends on:** 1
**Why:** one digest cannot serve many users.
**Owner sees:** no change yet.

- **Done when:** the seeded setup holds every current source.

### Story 3 — Scheduler
**Depends on:** none
**Why:** a schedule belongs to one operator.
**Owner sees:** each digest has its own time.

- **Done when:** each setup has one schedule job.

''', COMPLETE, flags=re.S).replace('Each service owns its data;', 'Each service owns its data in '
                                   'STORE;')


def runner_for(epic_text):
    """The fake runner program with this epic text for its design step. The text goes in as ASCII
    (`!a`): Python 3.9 reads a source line of a few thousand bytes in chunks and can cut a
    multi-byte character in two (`Non-UTF-8 code`). With FAKE_PLAN_REVIEW, the
    plan session also runs the plan review of the runner: the reviewer pick, then the findings
    question. With FAKE_NO_QUESTION it asks no planner question: the plan session has the draft,
    the reviewer pick and the findings question as its three prompts."""
    return f'''\
import json, os, re, shutil, subprocess, sys
from pathlib import Path
args = [a for a in sys.argv[1:] if a != '--no-color']
if args == ['--version']:
    print('ralphex ' + os.environ['FAKE_VERSION'])
    sys.exit(0)


def out(text, end='\\n'):
    print(text, end=end, flush=True)


def ask(question, options):
    # like the runner: fzf (the shim of the driver) says "no match", then the answer is on stdin
    subprocess.run([shutil.which('fzf'), '--prompt', question + ': ', '--height', '10'],
                   input='\\n'.join(options + ['Other (type your own answer)']) + '\\n',
                   text=True, capture_output=True)
    out('Enter your answer: ', end='')
    return sys.stdin.readline().strip()


def review(noun, text):
    out('\\n━━━ ' + noun + ' Draft ━━━\\n' + text + '━━━━━━━━━━━━━━━━━━\\n')
    out('Review the ' + noun.lower() + ' draft')
    for n, option in enumerate(('Accept', 'Revise', 'Interactive review', 'Reject'), 1):
        out(f'  {{n}}) {{option}}')
    out('Enter number (1-4): ', end='')
    if sys.stdin.readline().strip() != '1':
        sys.exit(1)


def plan_review(plan):
    # the review loop of the runner (plan_review_phase.go): the reviewer, the findings, the revision
    pick = ask('Review the plan before implementation?',
               ['External reviewer', 'Same agent', 'Skip review'])
    out('REVIEWER: ' + pick)
    if pick == 'Skip review':
        out('[26-01-01 10:00:03] plan review skipped')
        return
    out('\\n--- plan review round 1 ---\\n')
    out('[26-01-01 10:00:03] plan review findings:')
    out('[26-01-01 10:00:03]   1. MAJOR: Task 1 - no test step')
    picked = ask('Which findings should be applied?', ['All findings', 'None'])
    out('SELECTED: ' + picked)
    if picked == 'None':
        out('[26-01-01 10:00:03] no findings selected, plan left unchanged')
        return
    out('[26-01-01 10:00:03] applying selected findings to the plan...')
    plan.write_text(plan.read_text(encoding='utf-8') + '- [ ] test it\\n', encoding='utf-8')
    out('[26-01-01 10:00:04] plan revised')


with open(os.environ['FAKE_RUNS'], 'a', encoding='utf-8') as calls:
    calls.write(json.dumps({{'argv': args, 'cwd': os.getcwd()}}) + '\\n')
if args[0] == '--design':
    out('--- plan iteration 1 ---')
    text = {epic_text!a}.replace('STORE', ask('Which digest store?', ['Postgres', 'SQLite']))
    out('design draft ready for review')
    review('Design', text)
    epic = Path({DESIGN!r})
    epic.parent.mkdir(parents=True, exist_ok=True)
    epic.write_text(text, encoding='utf-8')
    out('design epic written: ' + epic.as_posix())
    out('\\ndesign creation completed in 1s, created ' + epic.as_posix())
    sys.exit(0)
if args[0] == '--plan':
    sid = re.match(r'Story (\\w+) ', args[1]).group(1)
    out('--- plan iteration 1 ---')
    tool = 'pytest' if os.environ.get('FAKE_NO_QUESTION') else ask(
        f'Which test tool for story {{sid}}?', ['pytest', 'unittest'])
    text = (f'# Plan: Story {{sid}}\\n\\n### Task 1: Write the code\\n\\n'
            f'- [ ] write src/story{{sid}}.py\\n- [ ] test it with {{tool}}\\n')
    review('Plan', text)
    plan = Path('docs/plans', f'20261210-story-{{sid}}.md')
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(text, encoding='utf-8')
    if os.environ.get('FAKE_PLAN_REVIEW'):
        plan_review(plan)
    out('plan creation completed in 1s, created ' + plan.as_posix())
    sys.exit(0)
plan = Path(args[0])
sid = plan.stem.rsplit('-', 1)[1]
out('--- task iteration 1 ---')
if os.environ.get('FAKE_REPLY_STORY') == sid:  # a prompt with no safe answer
    out('Enter your answer: ', end='')
    Path(os.environ['FAKE_REPLY']).write_text(sys.stdin.readline().strip(), encoding='utf-8')
Path('src').mkdir(exist_ok=True)
Path(f'src/story{{sid}}.py').write_text(f'STORY = {{sid!r}}\\n')
plan.write_text(plan.read_text().replace('- [ ]', '- [x]'))
subprocess.run(['git', 'add', '-A'], check=True, capture_output=True)
subprocess.run(['git', 'commit', '-qm', f'Task 1: story {{sid}}'], check=True, capture_output=True)
'''


RUNNER = runner_for(EPIC_TEXT)


def many_text(count, wave):
    """An epic of `count` stories in waves: the first `wave` stories depend on nothing, and each
    later story depends on the story `wave` places before it (so `wave` plan sessions at most run
    at the same time)."""
    blocks = ''.join(
        f'### Story {n} — Part {n}\n**Depends on:** {n - wave if n > wave else "none"}\n'
        f'**Why:** part {n} is missing.\n**Owner sees:** part {n}.\n\n'
        f'- **Done when:** part {n} is done.\n\n' for n in range(1, count + 1))
    return re.sub(r'### Story 1 .*?(?=## 5\.)', lambda _: blocks, COMPLETE, flags=re.S).replace(
        'Each service owns its data;', 'Each service owns its data in STORE;')


MANY, WAVE = 14, 7  # the stories of the large epic, and the stories of its first wave
MANY_IDS = tuple(str(n) for n in range(1, MANY + 1))
MANY_RUNNER = runner_for(many_text(MANY, WAVE))


class EpicCase(simple.ScenarioCase):
    """The fixture of the SIMPLE scenario (a real conductor, the fake decision model, a bare remote
    and fake ssh) with the epic runner of this file and the checked gh of
    test_autopilot_conductor_end_git."""

    runner = RUNNER
    wait_s = FLOW_S

    def setUp(self):
        super().setUp()
        base = Path(self.tmp.name)
        request_tool(base / 'bin', 'gh', CHECKED_GH)
        self.ci_calls = base / 'ci.jsonl'
        # a patch of `ciwait` does not reach a conductor process: its environment does
        self.env.update(FAKE_REMOTE=str(self.remote), FAKE_CI_CALLS=str(self.ci_calls),
                        AUTOPILOT_CI_POLL_S='0')

    def begin(self, *args, kind='complex', task=TASK):
        super().begin(*args, kind=kind, task=task)

    def story_record(self, sid):
        return conductrec.story(self.record(), sid)

    def starts(self):
        """The starts of the fake runner: (the design sessions, the plan sessions, the runs)."""
        found = lines(self.runs_file)
        return tuple([r for r in found if test(r['argv'][0])] for test in (
            lambda a: a == '--design', lambda a: a == '--plan', lambda a: not a.startswith('--')))

    def answer_each(self):
        """The user: accept each draft and say yes to the design review, as soon as each question
        is in the queue, until the conductor ends. No other question comes."""
        end = time.monotonic() + self.wait_s
        while self.record().get('state') not in conductrec.FINAL:
            if time.monotonic() > end:
                self.fail(f'the flow did not end in {self.wait_s} s: {self.record()}\n'
                          f'{self.output()}')
            for q in flows.flow_questions(self.flow):
                if flows.unanswered(q):
                    self.assertIn(q['question'], (*DRAFTS, epicexplain.QUESTION), q)
                    self.answer(q, *(('--action', 'accept') if q['kind'] == 'draft'
                                     else ('--choice', '1')))
            time.sleep(0.2)

    def assert_epic_done(self):
        """The flow is done: each story is planned, run, published, checked and merged in its
        order, the epic is in its completed folder and its pull request is open. Nobody but the
        driver worked on it, and only the decision model answered the planner questions."""
        self.assertEqual(self.ended(), {'flow': self.flow, 'conductor': 'done'})
        info = self.flow_json(self.flow)
        self.assertEqual((info['state'], set(info['workers'])), (flows.DONE, {conductrec.LABEL}))
        steps, epic = info['steps'], self.epic_wt(self.flow)
        self.assertEqual({sid: s['state'] for sid, s in steps.items()},
                         dict.fromkeys(STORIES, 'done'))
        # story 2 started from the merge of story 1
        git(epic, 'merge-base', '--is-ancestor', steps['1']['merged_sha'],
            steps['2']['forked_from'])
        for sid in STORIES:
            with self.subTest(story=sid):
                self.assertEqual(self.story_record(sid)['stage'], 'ended')
                self.assertTrue(steps[sid]['cleaned'], steps[sid])
                self.assertFalse(Path(steps[sid]['worktree']).exists())
                self.assertIsNone(self.remote_sha(steps[sid]['branch']))
                self.assertEqual(git(epic, 'show', f'{EPIC}:src/story{sid}.py'), f"STORY = '{sid}'")
        # one request for each story into the integration branch, then the one of the epic
        creates = [(c['--head'], c['--base']) for c in self.creates()]
        self.assertEqual(sorted(creates[:3]),
                         sorted((steps[sid]['branch'], EPIC) for sid in STORIES))
        self.assertEqual(creates[3:], [(EPIC, self.branch)])
        # the checks of each story request, and the gate reads the final request of the epic
        self.assertEqual({url: verdict for url, _, verdict in lines(self.ci_calls)},
                         {**{steps[sid]['pr']: 'SUCCESS' for sid in STORIES},
                          info['epic']['pr']: 'SUCCESS'})
        self.assertEqual((info['epic']['pr'], self.record()['epic']['pr']),
                         ('https://github.com/o/r/pull/14',) * 2)
        moved = f'docs/designs/completed/{Path(DESIGN).name}'
        self.assertEqual(info['design']['path'], moved)
        self.assertIn('Each service owns its data in SQLite;', git(epic, 'show', f'{EPIC}:{moved}'))
        self.assertEqual(self.remote_sha(EPIC), git(epic, 'rev-parse', EPIC))
        # the decision model answered the planner question of each session, with no question
        self.assertEqual(sorted(self.decisions()), [
            ('design-prompt', 'settled', 'answered', ['rule']),
            ('design-prompt', 'settled', 'asked', ['rule']),
            *[('plan-prompt', 'settled', 'answered', ['rule'])] * 3,
            *[('plan-prompt', 'settled', 'asked', ['rule'])] * 3])
        self.assertEqual(sorted((e['text'], e['reason']) for e in self.log(trivial=True)), [
            ('Which digest store? → SQLite', 'trivial: no new service'),
            *[(f'Which test tool for story {sid}? → unittest', 'trivial: no new service')
              for sid in STORIES]])
        self.assertEqual(sorted(c['event'] for c in lines(self.model_calls)),
                         [*['design-prompt'] * 2, *['plan-prompt'] * 6])
        self.assertEqual([len(found) for found in self.starts()], [1, 3, 3])  # no second start

    def asked_questions(self):
        """(question, who answered) of each question of the flow, sorted."""
        return sorted((q['question'], (q.get('answer') or {}).get('by'))
                      for q in flows.flow_questions(self.flow))


class ToTheEpicRequest(EpicCase):
    """From `flow start` to the epic pull request. The user answers each question."""

    def test_a_task_goes_to_the_epic_pull_request(self):
        self.begin()
        self.answer_each()
        self.assert_epic_done()
        self.assertEqual(self.asked_questions(), sorted([
            ('Accept the epic draft?', 'user'), (epicexplain.QUESTION, 'user'),
            *[('Accept the plan draft?', 'user')] * 3]))
        self.assert_no_worker()
        [design], plans, runs = self.starts()
        self.assertEqual((design['argv'][0], Path(design['cwd']).resolve()),
                         ('--design', self.repo.resolve()))
        self.assertIn(TASK, ' '.join(design['argv']))
        self.assertEqual(sorted(p['argv'][1].split(' ', 2)[1] for p in plans), list(STORIES))
        self.assertEqual(sorted(Path(r['argv'][0]).stem[-1] for r in runs), list(STORIES))


class NoChat(EpicCase):
    """Story 14: a chat that never calls `flow next` and never answers. The conductor starts the
    timer of each question; the flow takes each recommendation at its time and ends. The run
    prompt of story 1 has no safe answer and no recommendation: it waits until the test answers
    it, and story 2 (it depends on story 1) waits with it. Story 3 goes on beside them."""

    def test_each_recommendation_comes_at_its_time_and_free_text_waits(self):
        reply = Path(self.tmp.name) / 'reply.txt'
        timer = simple.TIMER_S
        self.env.update(AUTOPILOT_TIMEOUTS=f'design={timer}s,draft={timer}s',
                        FAKE_REPLY=str(reply), FAKE_REPLY_STORY='1')
        self.begin()
        def waits():
            steps = self.flow_json(self.flow)['steps']
            self.assertEqual(steps['2']['state'], 'queued')
            self.assertNotEqual(steps['3']['state'], 'queued')  # one open question stops no other
        q = self.free_text(waits)
        self.ended()
        self.unwatched_answers(*DRAFTS, epicexplain.QUESTION)  # before the first `flow next`
        self.assert_epic_done()
        self.assertEqual(reply.read_text(encoding='utf-8'), simple.REPLY)
        self.assertEqual(self.asked_questions(), sorted([
            ('Accept the epic draft?', 'auto'), (epicexplain.QUESTION, 'auto'),
            *[('Accept the plan draft?', 'auto')] * 3, (q['question'], 'user')]))
        self.assert_no_worker()


class NoReply(EpicCase):
    """Story 8 of the retry epic: nobody answers the run prompt of story 3, which has no safe answer. The
    story ends `blocked`, and the other two are merged. The flow ends with the final request as a draft
    that lists the story."""

    def test_a_story_with_no_answer_gives_a_draft_that_lists_it(self):
        timer = simple.TIMER_S
        self.env.update(AUTOPILOT_TIMEOUTS=','.join(
            f'{key}={timer}s' for key in ('design', 'draft', 'recovery')),
            FAKE_REPLY=str(Path(self.tmp.name) / 'reply.txt'), FAKE_REPLY_STORY='3')
        self.begin()
        self.assertEqual(self.ended(), {'flow': self.flow, 'conductor': 'done'})
        info = self.flow_json(self.flow)
        self.assertEqual((info['state'], info['result']), (flows.DONE, flowdone.INCOMPLETE))
        self.assertEqual({sid: step['state'] for sid, step in info['steps'].items()},
                         {'1': 'done', '2': 'done', '3': 'blocked'})
        self.assertEqual([(c['--head'], c['--base']) for c in self.creates()][2:],
                         [(EPIC, self.branch)])
        rows = common.read_json(Path(self.env['FAKE_PR_STATE']))
        [final] = [row for row in rows if row['url'] == info['epic']['pr']]
        self.assertEqual((final['draft'], final['state']), (True, 'open'))
        self.assertTrue(final['body'].startswith(f'{finalpr.START}\n**{finalpr.WARNING}.**'))
        self.assertIn('- **story 3**: `', final['body'])
        self.assertIn('The runner asked', final['body'])
        self.assertFalse([q for q in flows.flow_questions(self.flow) if flows.unanswered(q)])


class DecisionBudget(EpicCase):
    """Story 14: the decision starts are counted for each story, not for the whole flow. The fake
    runner runs the plan review of the runner (FAKE_PLAN_REVIEW): the reviewer pick, then the
    findings question. The chat never calls `flow next`, so a timer takes each draft."""

    def setUp(self):
        super().setUp()
        timer = simple.TIMER_S
        self.env.update(FAKE_PLAN_REVIEW='1', AUTOPILOT_TIMEOUTS=f'draft={timer}s,runtime={timer}s')

    def records(self):
        """The decision records of the flow, oldest first."""
        root = decide.decisions_dir(self.flow)
        return [common.read_json(d / 'decision.json') for d in sorted(
            root.iterdir(), key=lambda d: int(d.name[1:])) if decide.ID_RE.fullmatch(d.name)]

    def starts_of(self, story):
        """The decision starts of a story (None: of the design and the flow)."""
        return decidebudget.story_starts(self.flow, story)

    def questions_by(self):
        """(question, who answered) of each question of the flow, as a count."""
        return Counter((q['question'], (q.get('answer') or {}).get('by'))
                       for q in flows.flow_questions(self.flow))

    def assert_done(self, ids):
        """The flow is done: each story is done and its file is in the epic branch."""
        info = self.flow_json(self.flow)
        self.assertEqual((info['state'], set(info['workers'])), (flows.DONE, {conductrec.LABEL}))
        self.assertEqual({sid: step['state'] for sid, step in info['steps'].items()},
                         dict.fromkeys(ids, 'done'))
        epic = self.epic_wt(self.flow)
        for sid in ids:
            self.assertEqual(git(epic, 'show', f'{EPIC}:src/story{sid}.py'), f"STORY = '{sid}'")
        return info


class LargerThanTheOldLimit(DecisionBudget):
    """14 stories with three prompts each (the plan draft, the reviewer pick and the findings
    question): 42 starts for the stories, more than the old limit of 30 for the whole flow. The
    timer of each draft takes `accept`, so no question reaches the user."""

    runner = MANY_RUNNER
    wait_s = MANY_S

    def test_an_epic_with_many_stories_runs_to_its_end(self):
        self.env.update(FAKE_NO_QUESTION='1', AUTOPILOT_TIMEOUTS=f'design={simple.TIMER_S}s,'
                        f'draft={simple.TIMER_S}s')
        self.begin()
        self.ended()
        self.unwatched_answers(*DRAFTS, epicexplain.QUESTION)  # before the first `flow next`
        self.assert_done(MANY_IDS)  # no story is blocked
        # no question reaches the user: the timer took each draft and the design review
        self.assertEqual(self.questions_by(), Counter({
            ('Accept the epic draft?', 'auto'): 1, (epicexplain.QUESTION, 'auto'): 1,
            ('Accept the plan draft?', 'auto'): MANY}))
        # 42 starts for 14 stories, and no decision settles `budget` (or anything else but its
        # outcome): the draft of a story is `asked`, the two review prompts are `answered`
        recs = self.records()
        self.assertEqual(Counter(r['event'] for r in recs), Counter(
            {'design-prompt': 2, 'plan-prompt': MANY, 'review-choice': 2 * MANY}))
        for rec in recs:
            with self.subTest(decision=rec['ref']):
                self.assertEqual((rec['state'], rec['problem'], len(rec['starts'])),
                                 ('settled', None, 1))
                self.assertEqual(rec['outcome'], 'asked' if rec['event'] == 'plan-prompt'
                                 or rec['qid'] else 'answered')
        story_starts = sum(len(r['starts']) for r in recs if r['event'] != 'design-prompt')
        self.assertEqual(story_starts, 3 * MANY)
        self.assertGreater(story_starts, STORY_STARTS)  # the old limit of the flow
        for sid in MANY_IDS:
            self.assertEqual(self.starts_of(sid), 3, sid)  # far below `story_decision_starts`
        self.assertEqual(self.starts_of(None), 2)  # the design decisions: a group of their own
        self.assertEqual(len(lines(self.model_calls)), len(recs))
        self.assertFalse([e for e in self.log() if 'no decision start' in (e.get('reason') or '')])
        self.assertEqual([len(found) for found in self.starts()], [1, MANY, MANY])
        self.assert_no_worker()


class OneStorySpendsItsStarts(DecisionBudget):
    """One story of three has spent its `story_decision_starts` starts (old records in the flow, so no
    40 models start). Its prompts get no model: the planner question goes to the queue with its
    safe answer, the draft keeps `accept`, the reviewer pick takes its default and the findings
    question takes "All findings". The other two stories change nothing: they use their own
    starts, and the flow ends `done`. (Task 3 of Story 14: a prompt with no start left starts no
    decision, so none settles `budget` here. `decide.start` settles `gave-up/budget` for a call
    that comes anyway: `StoryBudget` in test_autopilot_decision.)"""

    SPENT = '1'

    def setUp(self):
        super().setUp()
        # with `simple.TIMER_S`, a timer takes a prompt before its decision starts on a busy machine
        self.env.update(AUTOPILOT_TIMEOUTS=f'draft={SLOW_TIMER_S}s,runtime={SLOW_TIMER_S}s')

    def spend(self, story):
        """The old records of the story: its starts are used up. Their refs."""
        refs = []
        for _ in range(STORY_STARTS // STARTS):
            rec = decide.new_record(self.flow, 'run-failed', {'story': story, 'session': 'old'}, 60)
            rec.update(state='settled', outcome='fixed',
                       starts=[{'session': None, 'source': 'rule', 'problem': 'launch'}] * STARTS)
            decide.save(rec)
            refs.append(rec['ref'])
        return refs

    def test_a_story_with_no_start_left_gets_no_model_and_no_other_story_changes(self):
        self.begin()
        draft = self.question('Accept the epic draft?')  # the user holds the stories back
        old = self.spend(self.SPENT)
        self.assertEqual(self.starts_of(self.SPENT), STORY_STARTS)
        self.assertFalse(decidebudget.starts_left(self.flow, self.SPENT))
        self.answer(draft, '--action', 'accept')
        self.answer(self.question(epicexplain.QUESTION), '--choice', '1')
        self.ended()
        info = self.assert_done(STORIES)  # the spent story did its work too
        # no model for the spent story: its records are the old ones, and no start is added
        recs = self.records()
        self.assertEqual([r['ref'] for r in recs if decidebudget.story_of(r, info) == self.SPENT],
                         old)
        self.assertEqual(self.starts_of(self.SPENT), STORY_STARTS)
        # the other stories: the planner question, the draft and the two review prompts, each with
        # one start
        for sid in ('2', '3'):
            with self.subTest(story=sid):
                found = [r for r in recs if decidebudget.story_of(r, info) == sid]
                self.assertEqual(Counter(r['event'] for r in found),
                                 Counter({'plan-prompt': 2, 'review-choice': 2}))
                self.assertEqual([len(r['starts']) for r in found], [1] * 4)
                self.assertTrue(decidebudget.starts_left(self.flow, sid))
        self.assertEqual(Counter(r['event'] for r in recs if r['event'] != 'run-failed'),
                         Counter({'design-prompt': 2, 'plan-prompt': 4, 'review-choice': 4}))
        self.assertEqual(len(lines(self.model_calls)), 10)  # the design and 2 stories
        # the prompts of the spent story: the planner question is in the queue with its safe answer
        # (the timer took it), the draft keeps `accept` (the timer took it too)
        mine = [q for q in flows.flow_questions(self.flow) if q.get('session') and decidebudget
                .session_story(self.flow, q['session'], info) == self.SPENT]
        self.assertEqual(sorted((q['decision'], q['kind'], q['recommend']['choice'],
                                 q['answer']['by']) for q in mine),
                         [('draft', 'draft', 1, 'auto'), ('runtime', 'question', 1, 'auto')])
        [asked] = [q for q in mine if q['decision'] == 'runtime']
        self.assertIn(f'story {self.SPENT}', asked['reason'])
        self.assertEqual(self.questions_by()[('Accept the epic draft?', 'user')], 1)
        self.assertEqual(self.questions_by()[(epicexplain.QUESTION, 'user')], 1)
        self.assertEqual(sum(n for (_, by), n in self.questions_by().items() if by == 'user'), 2)
        # the reviewer pick (and the findings question that it offers) took the driver answer once,
        # with a fixed reason and no decision of its own
        answered = [e for e in self.log(trivial=True) if 'no decision start' in e['reason']]
        self.assertTrue(answered)
        for entry in answered:
            self.assertEqual((entry['by'], entry['reason'], 'decision' in entry),
                             ('autopilot', f'no decision start is left for story {self.SPENT}',
                              False))
        self.assert_no_worker()


if __name__ == '__main__':
    unittest.main()

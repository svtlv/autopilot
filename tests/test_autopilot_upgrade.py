"""The upgrade from the 2.2.1 plugin: the CLI goes on with the flows of a 2.2.1 state folder.

Each test restores the 2.2.1 fixture (`legacy_state`) into its own new folder and runs the entry
file of this checkout as a process. The repository and its bare remote are real Git. The fake
runner, the fake decision model, `gh` and `ssh` are those of test_autopilot_simple_scenario, and the
test is the user who answers the questions.

    the finished flow   each read command works and writes nothing
    the active flow     its conductor and its plan session are lost. `flow recover` gives the
                        conductor, and the flow goes on to its pull request
    with no conductor   the same flow as a chat worker of 2.2.1 had it: `flow recover` gives the
                        lost session, and `flow conduct` takes the flow after it

After each run `assert_same_formats` compares the state folder with the one of 2.2.1: the files, the
keys of the records and their types. Each difference that is allowed is in a table below, with its
reason.

The pending decision of the fixture is in test_autopilot_upgrade_decision. This file starts real
processes, so it is in INTEGRATION of scripts/run_tests.py.
"""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import busfacts, common, guard, recover, watchdog  # noqa: E402
import legacy_state  # noqa: E402
import test_autopilot_simple_scenario as scenario  # noqa: E402  (no test of it runs twice)
from test_autopilot import fake_ssh  # noqa: E402
from test_autopilot_flows import DRIVER, git  # noqa: E402

DRAFT = 'Accept the plan draft?'

# --- the formats and places of 2.2.1

# an id or a number in the name of a file
IDS = ((re.compile(r'flow-\d{8}-\d{6}-[0-9a-f]{4}'), '<flow>'),
       (re.compile(r'\d{8}-\d{6}-[a-z]+-[0-9a-f]{4}'), '<session>'),
       (re.compile(r'(?<=[/.][dq])\d+'), '<N>'),
       (re.compile(r'(?:(?<=plan-explain-)|(?<=plan-round-)|(?<=draft-explain-))\d+'), '<N>'))
DATA_KEYS = ('handled', 'baseline', 'versions')  # their keys are data: `*` stands for each one

FLOW, SESSION = 'flows/<flow>/', 'sessions/<session>/'
# Each file name (but `plan-round` and `draft-explain`) and each key of the first two tables is in the
# source of 2.2.1 too. The fixture has none, because its flows never came to this point.
NEW_FILES = {
    FLOW + 'watcher.json': 'the lease of `flow next` (driver.md)',
    FLOW + 'retry.json': 'the tries of a decision in the retry rule (driver.md)',
    FLOW + 'plan-round-<N>.md': 'the plan of each round: the next one names its changes (driver.md)',
    FLOW + 'draft-explain-<N>.md': 'the explanation of the draft of a question (driver.md)',
    FLOW + 'decisions/d<N>/starts.json': 'the counted starts of a decision (driver.md)',
    FLOW + 'seen.json': 'the cursor of `flow next` (driver.md)',
    FLOW + 'to-post.json': 'the update lines of `flow next` for the Stop hook (driver.md)',
    SESSION + 'seen.json': 'the cursor of the chat in a session (driver.md)'}
EVENTS = {  # in events.jsonl, and in the last events of state.json
    'old new': 'the event `supervisor-restarted`',
    'session kept': 'the event `restored`',
    'prompt_id question qid': 'the event `prompt-dropped`: the new runner asked another question'}
NEW_KEYS = {
    FLOW + 'decisions/d<N>/decision.json': {
        '.starts[].timeout_s': 'each start has its own time limit',
        '.starts[].unlaunched': 'an ended start whose session had no supervisor: a later launch '
                                'of the same id is followed',
        '.abandoned': 'nobody needs the result, such as for a closed prompt: no later pass '
                      'starts its model',
        '.at_start': 'the facts of the start: a recovery of a lost record compares them',
        '.grant': 'the question, its author and the starts of an accepted answer (`fixtries`)',
        '.head': 'the head of the story branch when the model started (`conductprogress`)',
        '.starts[].head': 'the head of the story branch before this start',
        '.end_head': 'the tip that a model made: a commit of the owner is no fix (`decide`)'},
    FLOW + 'conductor.json': {
        '.commits': 'the CI record of each commit (driver.md)',
        '.taken': 'the recommended answers that a timer took (`conductrec`)',
        '.trail': 'each stage of each story in order (`conductrec`)',
        '.given_up': 'the part that nobody can go on with (`conductgiveup`)',
        '.halt_point': 'where the flow was before a stop or a pause, for `flow resume`',
        '.epic.dirty .epic.dirty.files .epic.dirty.files[] .epic.dirty.stage':
            'the files that hold the base merge and the publish of the epic (driver.md)',
        '.stories.simple.resume': 'a queued story whose run is done goes on',
        '.stories.simple.progress': 'the progress of each stage of a story',
        '.stories.simple.allowance': 'the fix attempts that a timer answer added',
        '.stories.simple.rebuilt': 'true for a story that `flow rebuild` found started',
        '.stories.simple.review_only': 'true when a run of a rebuilt story got `--review`'},
    FLOW + 'flow.json': {
        '.chat_account .chat_account_at .chat_account_owner': '`flow next` records the account',
        '.requests': 'the identity of each request, by branch (driver.md)',
        '.final_create': 'the branch, base and host of a create of the final request (driver.md)',
        '.publish.proof': 'the proof of the final request (driver.md)',
        '.result': 'complete or incomplete, at the end of a flow (`flowdone.close`)',
        '.unrecorded': 'the work with no creation record: the clean-up keeps it (driver.md)',
        '.cleanup': 'the record of the look for a later merge (`cleanwatch`)',
        '.report_git': 'the commit count for the final report (`reportgit`)',
        '.report_line': 'the line about the final report, at each end (`reportline`)',
        '.workers.planner.ended': 'the first claim of the conductor ends the old claim of a chat '
                                  'worker (`flows.claim`)'},
    FLOW + 'questions/q<N>.json': {
        '.rebound_from_prompt .rebound_prompt': 'the question moves to the resumed session',
        '.stale_reason': 'the resumed session asked another question',
        '.kept_answer': 'its time ended while its session was lost',
        '.delivered': 'the answer went to its session',
        '.explain': 'the file of the question, its revision and its explanation (`qsource`)',
        '.context': 'what happened, why now and the effect of each answer (`qcontext`)',
        '.no_end': 'a question with `never` from its start: more time gives it no end'},
    SESSION + 'session.json': {
        '.restore_from .restart_by': 'the session resumes another one',
        '.retry_step .limits_repo': 'the restart limit of the retry rule (driver.md)',
        '.budget_story': 'the story of a model session, for a decision that lost its files'},
    SESSION + 'state.json': {
        '.last_error': 'a lost session ends as `resumed as <session>`',
        '.sent_answer': 'the answer of a question of the queue',
        '.hook_marks': 'the hosts whose chat hook ran in this session, for `doctor` (driver.md)',
        '.plan_file .tasks.done .tasks.total .tasks.current_task': 'the session wrote its plan',
        **{' '.join(f'.events[].{key}' for key in keys.split()): why
           for keys, why in EVENTS.items()}},
    SESSION + 'events.jsonl': {
        ' '.join(f'.{key}' for key in keys.split()): why for keys, why in EVENTS.items()},
    SESSION + 'decisions.jsonl': {'.qid': 'the answer of a question of the queue'},
    SESSION + 'reported.json': {'.by': 'a resume closed the report of the lost session'}}
# What the fixture has and the flow loses on its way
GONE_FILES = {FLOW + 'conductor.lock': 'a conductor holds it only while it runs'}
GONE_KEYS = {
    FLOW + 'flow.json': {
        '.workers.driver.restarts': 'the count of the lost chat workers: the CLI has no such '
                                    'worker, and 2.2.1 reads a claim that has no count',
        '.workers.driver.step': 'a claim has no step: the conductor claims a stage only'},
    SESSION + 'worker.json': {
        '.since .started': 'the lease of a watch that ended has `ended` in their place'}}


def record_name(path):
    """The name of a file of the state folder, with a mark in place of each id and number."""
    for pattern, mark in IDS:
        path = pattern.sub(mark, path)
    return path


def shape(value, at='', found=None):
    """{key path: the JSON types there} of a JSON value. `[]` stands for each item of a list."""
    found = {} if found is None else found
    kinds = found.setdefault(at, set())
    if value is not None:  # null: the field has no value yet, so it fits each type
        kinds.add('number' if type(value) in (int, float) else type(value).__name__)
    if isinstance(value, dict):
        for key, item in value.items():
            shape(item, f"{at}.{'*' if at.rpartition('.')[2] in DATA_KEYS else key}", found)
    elif isinstance(value, list):
        for item in value:
            shape(item, f'{at}[]', found)
    return found


def shape_of(name, raw):
    """The shape of a JSON file; of a .jsonl file the one of all its lines. A text has none."""
    found = {}
    if name.endswith(legacy_state.JSON_FILES):
        text = raw.decode('utf-8')
        for part in text.splitlines() if name.endswith('.jsonl') else [text]:
            shape(json.loads(part), found=found)
    return found


def parent(key):
    """The key path of the record or list that holds this one."""
    return key[:-2] if key.endswith('[]') else key.rpartition('.')[0]


def listed(table):
    """{(record, key)} of a table of keys."""
    return {(record, key) for record, rows in table.items()
            for keys in rows for key in keys.split()}


def files_of(folder):
    """{path: bytes} of each file below the folder, with no file of the message bus: 2.2.1 has none
    and reads none, and each command posts the facts that the bus does not have (`busfacts.after`)."""
    found = {path.relative_to(folder).as_posix(): path for path in sorted(Path(folder).rglob('*'))}
    return {name: path.read_bytes() for name, path in found.items() if path.is_file()
            and not name.startswith('bus/') and path.name != busfacts.MARKS}


class UpgradeCase(scenario.ScenarioCase):
    """The restored fixture in place of the repository and the state folder of ScenarioCase."""

    def setUp(self):
        super().setUp()
        base = Path(self.tmp.name)
        self.old = legacy_state.restore(base / 'live')
        self.repo, self.state, self.remote = self.old.repo, self.old.state, self.old.remote
        self.branch = legacy_state.BRANCH
        git(self.repo, 'remote', 'set-url', 'origin', 'git@github.com:o/r.git')
        # FAKE_REMOTE: the fake gh shows the head of a request from this remote
        extra = {'AUTOPILOT_STATE_DIR': str(self.state), 'FAKE_REMOTE': str(self.remote),
                 **fake_ssh(base / 'bin', self.remote)}
        self.env.update(extra)
        patcher = mock.patch.dict(os.environ, extra)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertFalse(self.old.old_plugin.exists())
        self.flow, self.process = self.old.active, None
        self.before = files_of(self.state)

    # the user ---------------------------------------------------------------------------------

    def recovery(self, flow=None):
        """What `flow recover` gives for the flow, in both forms. It writes nothing."""
        quiet = not self.process  # a live conductor writes its own files
        before = quiet and files_of(self.state)
        args = ('flow', 'recover', '--flow', flow or self.flow)
        text = subprocess.run([sys.executable, str(DRIVER), *args], cwd=self.repo, env=self.env,
                              capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(text.returncode, 0, text.stderr)
        out = self.ap(*args, '--json')
        for item in out['items']:
            self.assertIn(f"run here: {item['command']}", text.stdout)
        if quiet:
            self.assertEqual(files_of(self.state), before)
        return out

    def command(self, item):
        """The arguments of the command of an item, without `AP`."""
        words = shlex.split(item['command'])
        self.assertEqual(words[0], 'AP')
        return words[1:]

    def conduct(self, args):
        """Run `flow conduct` in the background, as the chat does."""
        self.assertEqual(args, ['flow', 'conduct', '--flow', self.flow])
        with self.out_file().open('wb') as out:
            self.process = subprocess.Popen([sys.executable, str(DRIVER), *args], cwd=self.repo,
                                            env=self.env, stdout=out, stderr=out)
        self.pid = self.process.pid
        self.addCleanup(self.end_conductor)
        self.wait_for(lambda: self.record().get('pid') == self.pid, 'the new conductor')

    def end_conductor(self):
        """It is a child of this test: without the wait it would still look alive."""
        self.process.kill()
        self.process.wait()

    def ended(self):
        self.wait_for(lambda: self.process.poll() is not None, 'end of the conductor', ending=True)
        return super().ended()

    def out_file(self):
        return Path(self.tmp.name) / 'conduct.log'

    def output(self):
        path = self.out_file()
        return path.read_text(encoding='utf-8', errors='replace') if path.is_file() else ''

    # the formats ------------------------------------------------------------------------------

    def assert_same_formats(self):
        """The formats and places of 2.2.1 are the ones of the CLI: a table above has the reason
        of each difference."""
        self.wait_for(lambda: all(common.owner_gone(*owner) for owner in self.owners()
                                  if owner[0]), 'end of each process', ending=True)
        before, after = self.before, files_of(self.state)
        records = {}  # the shape of each record of 2.2.1, from all its files in the fixture
        for name, raw in before.items():
            known = records.setdefault(record_name(name), {})
            for key, kinds in shape_of(name, raw).items():
                known.setdefault(key, set()).update(kinds)
        new_keys, gone_keys, changed = set(), set(), set()
        for name, raw in after.items():
            record, now = record_name(name), shape_of(name, raw)
            known = records.get(record, {})
            # only the first new key of a path counts, not the keys below it
            new_keys |= {(record, key) for key in now if key not in known and parent(key) in known}
            changed |= {(name, key) for key, kinds in now.items()
                        if known.get(key) and not kinds <= known[key]}
            if name in before:
                gone_keys |= {(record, key) for key in shape_of(name, before[name])
                              if key not in now and parent(key) in now}
                if name.endswith('.jsonl') and not raw.startswith(before[name]):
                    changed.add((name, 'an old line'))
        self.maxDiff = None
        for what, found, allowed in (
                ('a new file', {record_name(name) for name in after} - set(records), NEW_FILES),
                ('a gone file', {record_name(name) for name in set(before) - set(after)},
                 GONE_FILES),
                ('a new key', new_keys, listed(NEW_KEYS)),
                ('a gone key', gone_keys, listed(GONE_KEYS)),
                ('another type or line', changed, ())):
            self.assertEqual(found - set(allowed), set(), f'{what} with no reason in a table')
        for name in before:  # the flows that nobody continued stay as they are
            if name.startswith('flows/') and self.flow not in name:
                self.assertEqual(after[name], before[name], name)


class FinishedFlow(UpgradeCase):

    def test_the_read_commands_work_and_write_nothing(self):
        flow = self.old.finished
        status = self.ap('flow', 'status', '--flow', flow)
        self.assertEqual((status['state'], status['publish']['pr'], status['active_claims']),
                         ('done', 'https://github.com/o/r/pull/1', []))
        self.assertEqual([(s['kind'], s['status']) for s in status['sessions']], [('run', 'done')])
        found = self.recovery(flow)
        self.assertEqual((found['items'], found['why']), ([], 'it is done'))
        report = self.ap('report', '--flow', flow)
        self.assertEqual(report['git']['published'], 'Opened pull request '
                         'https://github.com/o/r/pull/1 (feature/cache into main)')
        self.assertEqual([(q['state'], q['by']) for q in report['questions']],
                         [('answered', 'user')])
        self.assertEqual(files_of(self.state), self.before)


class ActiveFlow(UpgradeCase):

    def setUp(self):
        super().setUp()
        self.lost = self.story()['plan_session']

    def test_a_lost_conductor_goes_on_to_the_request(self):
        [item] = self.recovery()['items']
        self.assertEqual((item['action'], item['stage'], item['command']),
                         ('continue', 'plan', f'AP flow conduct --flow {self.flow}'))
        self.conduct(self.command(item))
        found = self.recovery()  # a live conductor owns the flow
        self.assertEqual((found['items'], found['why']),
                         ([], recover.conducted(self.flow, self.flow_json(self.flow))))
        # the watchdog, which is off in tests, starts the lost plan session again
        everyone = watchdog.load_sessions()
        self.assertEqual(watchdog.decide(everyone[self.lost], everyone, common.now()).action,
                         watchdog.RESTART)
        new = self.ap('resume', self.lost, '--by', guard.WATCHDOG)['session']
        # the runner asks again: the model answers its question, the user takes the new draft
        self.answer(self.question(DRAFT, 2), '--action', 'accept')
        self.assertEqual(self.asked(DRAFT)[0]['state'], 'stale')  # the question of 2.2.1
        self.choose(self.question(), scenario.HERE)
        self.assert_published('here')
        self.assertEqual(self.story()['plan_session'], new)
        self.assertEqual([d[:3] for d in self.decisions()],
                         [('plan-prompt', 'settled', 'answered'),
                          ('plan-prompt', 'settled', 'asked')] * 2)
        self.assert_same_formats()

    def worker_flow(self):
        """The flow as 2.2.1 has it with `driver_steps = off`: a chat worker holds the claim, and
        there is no conductor."""
        folder = common.flow_dir(self.flow)
        info = self.flow_json(self.flow)
        del info['conduct']
        info['workers'] = {'planner': dict(info['workers']['driver'], worker='planner')}
        common.write_json(folder / 'flow.json', info)
        (folder / 'leases/driver.json').rename(folder / 'leases/planner.json')
        for name in ('conductor.json', 'conductor.lock', 'conductor/conductor.log'):
            (folder / name).unlink()
        self.before = files_of(self.state)

    def prompt(self, session, kind):
        """The open prompt of the session, as soon as it has this kind."""
        path = self.state / 'sessions' / session / 'state.json'

        def waits():
            found = (common.read_json(path, {}) or {}).get('waiting') or {}
            return found if found.get('kind') == kind else None
        return self.wait_for(waits, f'prompt of the kind {kind}')

    def test_a_lost_session_with_no_conductor_resumes(self):
        self.worker_flow()
        [item] = self.recovery()['items']
        self.assertEqual((item['action'], item['stage'], item['command']),
                         ('resume', 'plan', f'AP resume {self.lost}'))
        new = self.ap(*self.command(item))['session']
        for kind, *answer in (('question', '--choice', '2'), ('draft', '--action', 'accept')):
            prompt = self.prompt(new, kind)
            self.ap('answer', new, '--prompt', str(prompt['id']), *answer, '--by', 'user')
        state = self.state / 'sessions' / new / 'state.json'
        self.wait_for(lambda: common.read_json(state, {}).get('status') == 'done',
                      'end of the plan session')
        self.assertTrue((self.repo / scenario.PLAN_REL).is_file())
        # nobody goes on by itself: the user starts the conductor, and it takes the plan
        found = self.recovery()
        self.assertEqual((found['items'], found['why']), ([], recover.NO_CONDUCTOR))
        self.conduct(['flow', 'conduct', '--flow', self.flow])
        self.choose(self.question(), scenario.HERE)
        self.ended()
        self.assertEqual(self.flow_json(self.flow)['state'], 'done')
        self.assertEqual((self.story()['plan_session'], self.decisions()[2:]), (new, []))
        self.assert_same_formats()


if __name__ == '__main__':
    unittest.main()

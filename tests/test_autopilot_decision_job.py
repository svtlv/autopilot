"""Autopilot Story 10: the job file and the result file of a decision model (`decidejob`), and the
headless command of each host row (`hostenv.headless_of`). Story 9 adds the route type of each event
(`Event.route`) and the model and effort flags of each host row (`hostenv.model_args`)."""
import base64
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import busrules, common, decidejob, resources  # noqa: E402
from autopilot_driver.decidejob import ResultError, parse_result, secret_in  # noqa: E402

SUBJECTS = {
    'design-prompt': ('session', 'prompt'), 'plan-prompt': ('session', 'prompt'),
    'review-choice': ('session', 'prompt'), 'design-format': ('file',),
    'run-failed': ('story', 'session'), 'ci-failed': ('story', 'pr'),
    'merge-conflict': ('story',), 'plan-change': ('story', 'file'),
}


def job(text='the event text', rules=(), event='plan-prompt', subject=None, findings=None):
    subject = subject or {'session': 'ap-1', 'prompt': '3'}
    return decidejob.build_job('d1', 'flow-1', event, subject, text, list(rules),
                               '/state/flows/flow-1/decisions/d1/result.json', findings=findings)


def finding(number, text, severity='MAJOR'):
    return {'n': number, 'severity': severity, 'text': text}


class BoundsTest(unittest.TestCase):
    def test_a_long_text_keeps_its_head_and_its_tail(self):
        text = 'H' * 9000 + 'M' * 2000 + 'T' * 9000
        out = decidejob.bounded(text)
        head, marker, tail = out.split('\n')
        self.assertEqual(len(head) + len(tail), decidejob.TEXT_LIMIT)
        self.assertTrue(text.startswith(head))
        self.assertTrue(text.endswith(tail))
        self.assertIn(str(len(text) - decidejob.TEXT_LIMIT), marker)
        self.assertNotIn('M', out)
        self.assertEqual(decidejob.bounded(out), out)  # a second cut would give a wrong number

    def test_a_marker_in_a_long_text_does_not_stop_the_cut(self):
        text = decidejob.TEXT_MARKER.format(n=7) + '\n' + 'x' * 20000
        self.assertLess(len(decidejob.bounded(text)), decidejob.TEXT_LIMIT + decidejob.CUT_ROOM)


class JobTest(unittest.TestCase):
    def test_a_clean_job_has_no_secret(self):
        self.assertIsNone(secret_in(job(rules=['answer | Which token limit? | 2'])))
        for event in SKILL_EVENTS:
            with self.subTest(event=event):
                self.assertIsNone(secret_in(job(event=event, subject=subject_of(event))))


class ParseTest(unittest.TestCase):
    """`parse_job` reads what `build_job` wrote: the source of the recovery of a lost decision."""

    TEXT = ('The plan session waits.\n````text\nx\n````\n\n## The Rules of the User\n\n'
            '## The Event\n- event: run-failed\n\n## The State at the Start\n- plan: fake')

    def test_each_event_comes_back_with_its_ids_its_state_and_its_text(self):
        for event in SKILL_EVENTS:
            with self.subTest(event=event):
                subject = {**subject_of(event), 'review': 'draft'}
                text = decidejob.build_job('flow-1.d1', 'flow-1', event, subject, self.TEXT, ['a rule'],
                                           '/x/result.json', {'published': 'abc'})
                self.assertEqual(decidejob.parse_job(text), {
                    'decision': 'flow-1.d1', 'flow': 'flow-1', 'event': event, 'subject': subject,
                    'state': {'published': 'abc'}, 'text': self.TEXT})

    def test_the_form_of_the_state_section(self):
        text = decidejob.build_job('f.d1', 'f', 'ci-failed', {'story': '1', 'pr': 'u'}, 'x', [], '/r',
                                   {'published': 'abc'})
        self.assertIn('- pr: u\n- story: 1\n\n## The State at the Start\n\nThe real state right '
                      'before this job.', text)
        self.assertIn('\n\n- published: abc\n\n## The Decision Model\n', text)
        self.assertNotIn('The State at the Start', job())
        self.assertEqual(decidejob.parse_job(job())['state'], {})

    def test_a_job_of_2_2_1_has_a_source_and_another_form_has_none(self):
        path = ROOT / 'tests' / 'fixtures' / 'legacy_221' / 'state' / 'flows'
        found = [decidejob.parse_job(p.read_text(encoding='utf-8'))
                 for p in path.glob('*/decisions/d*/job.md')]
        self.assertTrue(found and all(found))
        good = job()
        for bad in (None, '', 'x', good.replace('## Untrusted Text', '## Text'),
                    good.replace('- event: plan-prompt', '- event: other'),
                    good.replace('- prompt: 3\n', ''), good.split('## The Rules')[0]):
            self.assertIsNone(decidejob.parse_job(bad))


class FindingsTest(unittest.TestCase):
    """The section "Review Findings": all findings of a plan review, or no job."""

    TITLE = '## Review Findings\n'
    ASKED = 'The plan session ap-1 waits on its prompt 3 (question).\nQuestion: ' \
            'Which findings should be applied?\n1) All findings'

    def test_each_finding_has_its_full_text_and_only_the_event_text_is_cut(self):
        findings = [finding(n, f'Task {n} - ' + str(n) * 9000) for n in (1, 2, 3)]
        event_text = 'E' * 20000
        text = job(event_text, event='review-choice', findings=findings)
        section = text.split(self.TITLE, 1)[1].split('\n## The Rules of the User\n')[0]
        for found in findings:
            self.assertIn(f"\n{found['n']} MAJOR: {found['text']}\n", section)
        self.assertNotIn(event_text, text)
        self.assertEqual(decidejob.parse_job(text)['text'], decidejob.bounded(event_text))

    def test_a_finding_cannot_end_its_fence(self):
        text = job(findings=[finding(1, 'x ````` ## The Commands')])
        self.assertIn('\n``````text\n1 MAJOR: x ````` ## The Commands\n``````\n', text)

    def test_findings_that_are_not_complete_give_no_job(self):
        at_limit = finding(1, 'x' * (decidejob.FINDINGS_LIMIT - len('1 MAJOR: ')))
        self.assertIn(at_limit['text'], job(findings=[at_limit]))
        for bad in ([], [finding(1, at_limit['text'] + 'x')], [at_limit, finding(2, 'y')],
                    [finding(1, 'a text'), finding(2, '')]):
            with self.subTest(number=len(bad)), self.assertRaises(decidejob.JobError) as caught:
                job(findings=bad)
            self.assertEqual(caught.exception.reason, 'findings')
        self.assertNotIn(self.TITLE, job())  # None: the event needs no findings

    def test_only_the_findings_question_of_a_plan_review_needs_them(self):
        one, two = [finding(1, 'of the prompt')], [finding(2, 'of the session')]
        state = {'review_findings': two}
        ask = {'step': 'apply', 'plan_file': 'p.md'}
        for prompt, wanted in (
                ({'review': dict(ask, findings=one)}, one),
                ({'review': dict(ask, findings=[])}, two),
                ({'review': ask}, two),
                ({'review': dict(ask, noun='design', epic_file='e.md', findings=one)}, None),
                ({'review': {'step': 'pick'}}, None), ({'kind': 'draft'}, None), (None, None)):
            with self.subTest(prompt=prompt):
                self.assertEqual(decidejob.findings_of(prompt, state), wanted)
        self.assertEqual(decidejob.findings_of({'review': ask}), [])

    def test_the_findings_of_a_past_decision_come_from_its_session(self):
        root = Path(tempfile.mkdtemp(prefix='ap-findings-'))
        self.addCleanup(shutil.rmtree, root, True)
        subject = {'session': 'ap-1', 'prompt': '3'}
        found = [finding(1, 'of the session')]
        with unittest.mock.patch.object(common, 'state_root', return_value=root):
            def read(event='review-choice', text='', **state):
                common.write_json(root / 'sessions' / 'ap-1' / 'state.json', state)
                return decidejob.read_findings(event, subject, text)
            # a session that is gone: only the event text says what the prompt was
            self.assertEqual(decidejob.read_findings('review-choice', subject, self.ASKED), [])
            self.assertIsNone(decidejob.read_findings('review-choice', subject, 'Question: Which?'))
            (root / 'sessions' / 'ap-1').mkdir(parents=True)
            waiting = {'id': 3, 'review': {'step': 'apply'}}
            self.assertEqual(read(waiting=waiting, review_findings=found), found)
            self.assertEqual(read(waiting=waiting), [])
            self.assertIsNone(read(event='plan-prompt', waiting=waiting, review_findings=found))
            pick = {'id': 3, 'review': {'step': 'pick'}}
            self.assertIsNone(read(waiting=pick, review_findings=found))
            # the prompt closed: the session keeps the findings
            self.assertEqual(read(text=self.ASKED, review_findings=found), found)


DESIGN_EVENTS = ('design-prompt', 'design-format')
STORY_EVENTS = ('plan-prompt', 'review-choice', 'run-failed', 'plan-change',  # Stories 11, 13
                'ci-failed', 'merge-conflict')  # Story 12
SKILL_EVENTS = DESIGN_EVENTS + STORY_EVENTS


def subject_of(event):
    return {key: 'ap-1' if key == 'session' else '3' for key in SUBJECTS[event]}


class SkillTextTest(unittest.TestCase):
    """The job of each event with `skill` holds the decision-model text (Story 7): the model reads
    no file outside its job. A design event also holds the design-format text."""

    DECISION = '## The Decision Model\n'
    FORMAT = '## The Design Format\n'

    def test_the_job_holds_the_decision_model_text(self):
        model = resources.read_text('decision-model.md').rstrip()
        for event in SKILL_EVENTS:
            with self.subTest(event=event):
                text = job(event=event, subject=subject_of(event))
                self.assertIn(self.DECISION, text)
                self.assertIn(model, text)
                self.assertNotIn('## The Skill Text', text)

    def test_only_a_design_event_holds_the_design_format(self):
        design = resources.read_text('design-format.md').rstrip()
        for event in SKILL_EVENTS:
            with self.subTest(event=event):
                text = job(event=event, subject=subject_of(event))
                self.assertEqual(self.FORMAT in text, event in DESIGN_EVENTS)
                self.assertEqual(design in text, event in DESIGN_EVENTS)

    def test_the_commands_of_the_events_stay_the_only_list(self):
        for event in SKILL_EVENTS:
            with self.subTest(event=event):
                text = job(event=event, subject=subject_of(event))
                self.assertNotIn(' guide', text)  # no `guide` command in a job
                commands = text.split('## The Commands', 1)[1].split('## The Result Contract')[0]
                for words in decidejob.EVENTS[event].commands:
                    self.assertIn(decidejob.command_line(words), commands)

    def test_a_job_names_no_file_of_the_plugin(self):
        for event in SKILL_EVENTS:
            with self.subTest(event=event):
                text = job(event=event, subject=subject_of(event))
                for named in ('autopilot-design/references', 'PLUGIN_ROOT', 'driver.md',
                              'recovery.md', 'orchestrator.md', 'SKILL.md', 'references/'):
                    self.assertNotIn(named, text)

    def test_the_merge_conflict_job_holds_its_own_rules(self):
        """The rules of "Flows, Workers and Conflicts" of the plugin are in the job text itself: the
        merge, the new publish and the give-up with one question, with no side taken without a check."""
        text = ' '.join(job(event='merge-conflict', subject=subject_of('merge-conflict')).split())
        for rule in ('Never take one side of a conflict without a check',
                     'merges `epic/<slug>` into the story branch',
                     'asks one question (step 6) and takes no side of a conflict without a check',
                     'Never abort an open merge', 'leave an open merge open and write `gave-up`'):
            with self.subTest(rule=rule):
                self.assertIn(rule, text)
        self.assertNotIn('git merge --abort', text)
        self.assertNotIn('Flows, Workers and Conflicts', text)

    def test_no_job_tells_the_model_to_merge_a_story(self):
        for event in SKILL_EVENTS:
            with self.subTest(event=event):
                self.assertNotIn('design merge', job(event=event, subject=subject_of(event)))
        commands = decidejob.EVENTS['merge-conflict'].commands
        self.assertEqual(commands, ('flow status', 'publish', 'question add', 'question list'))

    def test_the_run_failed_job_names_no_plugin_file(self):
        text = job(event='run-failed', subject=subject_of('run-failed'))
        self.assertIn('## Event `run-failed`', text)
        text = text.replace(decidejob.chat_section(), '')  # its `../bin` is beside the outbox
        self.assertNotRegex(text, r'\.\./|\bplugin/|[a-z-]+\.md`?\s+\(the folder')

    def test_a_missing_data_file_fails_the_job_build(self):
        empty = Path(tempfile.mkdtemp(prefix='ap-skill-'))
        self.addCleanup(lambda: empty.rmdir())
        with unittest.mock.patch.object(resources, 'DATA', empty):
            for event in SKILL_EVENTS:
                with self.subTest(event=event), \
                        self.assertRaises(decidejob.JobError) as caught:
                    job(event=event, subject=subject_of(event))
                self.assertEqual(caught.exception.reason, 'no-skill')

    def test_a_missing_design_format_stops_only_a_design_event(self):
        folder = Path(tempfile.mkdtemp(prefix='ap-skill-'))
        self.addCleanup(lambda: shutil.rmtree(folder, True))
        (folder / 'decision-model.md').write_text('# model\n', encoding='utf-8')
        with unittest.mock.patch.object(resources, 'DATA', folder):
            for event in SKILL_EVENTS:
                with self.subTest(event=event):
                    if event in DESIGN_EVENTS:
                        with self.assertRaises(decidejob.JobError):
                            job(event=event, subject=subject_of(event))
                    else:
                        self.assertIn('# model', job(event=event, subject=subject_of(event)))

    def test_a_text_with_a_long_fence_keeps_its_fence_closed(self):
        folder = Path(tempfile.mkdtemp(prefix='ap-skill-'))
        self.addCleanup(lambda: shutil.rmtree(folder, True))
        (folder / 'decision-model.md').write_text('# model\n```` four\n', encoding='utf-8')
        with unittest.mock.patch.object(resources, 'DATA', folder):
            text = job(event='plan-prompt')
        section = text.split(self.DECISION, 1)[1]
        self.assertIn('`````markdown\n# model\n```` four\n`````\n', section)


class ChatTest(unittest.TestCase):
    """The rules of the team chat of a decision model."""

    def test_each_job_holds_the_rules_one_time_and_reads_as_before(self):
        for event in SKILL_EVENTS:
            with self.subTest(event=event):
                subject = subject_of(event)
                text = job(event=event, subject=subject)
                self.assertEqual(text.count(busrules.HEADING), 1)
                for rule in busrules.RULES:
                    self.assertEqual(text.count(f'- {rule}\n'), 1)
                commands = text.index('\n## The Commands\n')
                self.assertLess(commands, text.index(busrules.HEADING))
                self.assertLess(text.index(busrules.HEADING), text.index('\n## The Result Contract\n'))
                self.assertIn('is not a driver command', text)
                found = decidejob.parse_job(text)
                with unittest.mock.patch.object(decidejob, 'chat_section', lambda: ''):
                    self.assertEqual(found, decidejob.parse_job(job(event=event, subject=subject)))
                self.assertEqual((found['subject'], found['text']), (subject, 'the event text'))

    def test_the_rules_are_no_secret(self):
        rec = {'flow': 'flow-1', 'ref': 'flow-1.d1', 'event': 'plan-prompt',
               'subject': {'session': 'ap-1', 'prompt': '3'}}
        with unittest.mock.patch.object(decidejob, 'flow_rules', return_value=[]):
            text = decidejob.safe_job(rec, 'the event text', '/state/result.json', [])
        self.assertIn(busrules.HEADING, text)


class SecretTest(unittest.TestCase):
    def test_a_secret_argument_refuses(self):
        for text in ('claude_args = --api-key=sk-abc123', 'run with --api_key "s3cr3t value"',
                     "--apikey 'x'"):
            with self.subTest(text=text):
                self.assertEqual(secret_in(text), 'secret-arg')

    def test_a_secret_line_refuses(self):
        for text in ('api_key = sk-123', 'notify_smtp_password: hunter22',
                     'line one\n  - GITHUB_TOKEN=ghp_abc', '# client_secret = "xyz"',
                     'notify_webhook_urls = https://hooks.example/abc', 'token: abc'):
            with self.subTest(text=text):
                self.assertEqual(secret_in(text), 'secret-line')

    def test_a_masked_value_passes(self):
        for text in ('api_key = <set>', 'notify_smtp_password: ***', 'token = [hidden]',
                     'secret: [REDACTED]', 'password =', '--api-key=<set>',
                     'bytes_per_token = 4', 'the token limit was hit'):
            with self.subTest(text=text):
                self.assertIsNone(secret_in(text))

    def test_a_known_secret_value_refuses_in_each_form(self):
        secret = 'ab/cd+ef:gh'
        for form in (secret, 'ab%2Fcd%2Bef%3Agh', base64.b64encode(secret.encode()).decode()):
            with self.subTest(form=form):
                self.assertEqual(secret_in(f'the log said {form} here', [secret]),
                                 'secret-value')
        self.assertIsNone(secret_in('nothing here', [secret]))

    def test_a_short_known_value_is_not_looked_for(self):
        self.assertIsNone(secret_in('the value is true', ['true']))

    def test_known_secrets_reads_the_runner_configs(self):
        home = tempfile.mkdtemp(prefix='ap-decision-job-')
        repo = Path(tempfile.mkdtemp(prefix='ap-decision-repo-'))
        Path(home, 'config').write_text(
            'notify_telegram_token = 12345:AAbbCCddEEff\n'
            'claude_args = exec claude --api-key=sk-route-key9 -- --verbose\n'
            'executor = claude\n', encoding='utf-8')
        (repo / '.ralphex').mkdir()
        (repo / '.ralphex/config').write_text('notify_smtp_password = "pw-local-77"\n',
                                              encoding='utf-8')
        with unittest.mock.patch.dict(os.environ, {'RALPHEX_CONFIG_DIR': home}):
            found = decidejob.known_secrets(repo)
            self.assertIsNone(secret_in('a text', found))
            for value in ('12345:AAbbCCddEEff', 'AAbbCCddEEff', 'sk-route-key9', 'pw-local-77'):
                with self.subTest(value=value):
                    self.assertIn(value, found)
                    self.assertEqual(secret_in(f'x {value} y', found), 'secret-value')
            self.assertNotIn('claude', found)

    def test_a_plain_word_of_a_webhook_path_is_no_secret(self):
        home = tempfile.mkdtemp(prefix='ap-decision-job-')
        url = 'https://hooks.slack.com/services/T0AB12CD/B0CD34EF/XyZtoken12345678'
        Path(home, 'config').write_text(f'notify_webhook_urls = {url}\n', encoding='utf-8')
        with unittest.mock.patch.dict(os.environ, {'RALPHEX_CONFIG_DIR': home}):
            found = decidejob.known_secrets(None)
        self.assertNotIn('services', found)
        self.assertIsNone(secret_in('restart the services of the app', found))
        for value in (url, 'T0AB12CD', 'B0CD34EF', 'XyZtoken12345678'):
            with self.subTest(value=value):
                self.assertEqual(secret_in(f'x {value} y', found), 'secret-value')

    def test_a_query_value_of_letters_and_a_short_path_stay_secrets(self):
        home = tempfile.mkdtemp(prefix='ap-decision-job-')
        url = 'https://hooks.example.test/api/v1?key=AbcDefGhiJkl'
        Path(home, 'config').write_text(f'notify_webhook_urls = {url}\n', encoding='utf-8')
        with unittest.mock.patch.dict(os.environ, {'RALPHEX_CONFIG_DIR': home}):
            found = decidejob.known_secrets(None)
        for value in ('AbcDefGhiJkl', 'api/v1'):
            with self.subTest(value=value):
                self.assertEqual(secret_in(f'x {value} y', found), 'secret-value')

    def test_known_secrets_skips_an_unreadable_config(self):
        home = tempfile.mkdtemp(prefix='ap-decision-job-')
        os.mkdir(os.path.join(home, 'config'))  # a folder, not a config file
        with unittest.mock.patch.dict(os.environ, {'RALPHEX_CONFIG_DIR': home}):
            self.assertEqual(decidejob.known_secrets(None), [])


class ResultTest(unittest.TestCase):
    def test_each_wrong_result_is_refused_with_its_class(self):
        good = {'outcome': 'fixed', 'summary': 'done'}
        cases = {
            'size': json.dumps(dict(good, summary='x' * 5000)),
            'encoding': b'{"outcome": "fixed", "summary": "\xff"}',
            'not-json': '{"outcome": "fixed", "summary": "done"',
            'not-object': '[{"outcome": "fixed", "summary": "done"}]',
            'duplicate-key': '{"outcome": "fixed", "outcome": "asked", "summary": "s"}',
            'keys': json.dumps(dict(good, extra=1)),
            'outcome': json.dumps(dict(good, outcome='done')),
            'summary': json.dumps(dict(good, summary='two\nlines')),
            'qid': json.dumps({'outcome': 'asked', 'summary': 's'}),
        }
        for reason, text in cases.items():
            with self.subTest(reason=reason):
                with self.assertRaises(ResultError) as caught:
                    parse_result(text)
                self.assertEqual(caught.exception.reason, reason)
                self.assertEqual(str(caught.exception), reason)

    def test_more_wrong_forms(self):
        cases = [
            ('not-json', '{"outcome": "fixed", "summary": NaN}'),
            ('not-json', '{"outcome": "fixed", "summary": "s", "qid": Infinity}'),
            ('not-json', '{"outcome": "fixed", "summary": "s"} {}'),
            ('not-json', ''),
            ('keys', '{"outcome": "fixed"}'),
            ('keys', '{"summary": "s"}'),
            ('outcome', '{"outcome": ["fixed"], "summary": "s"}'),
            ('summary', '{"outcome": "fixed", "summary": ""}'),
            ('summary', '{"outcome": "fixed", "summary": "   "}'),
            ('summary', '{"outcome": "fixed", "summary": 5}'),
            ('summary', json.dumps({'outcome': 'fixed', 'summary': 'x' * 201})),
            ('summary', json.dumps({'outcome': 'fixed', 'summary': 'a b'})),
            ('qid', '{"outcome": "fixed", "summary": "s", "qid": "flow-1.q1"}'),
            ('qid', '{"outcome": "asked", "summary": "s", "qid": ""}'),
            ('qid', '{"outcome": "asked", "summary": "s", "qid": 3}'),
            ('qid', '{"outcome": "asked", "summary": "s", "qid": "a b"}'),
            ('qid', '{"outcome": "asked", "summary": "s", "qid": "flow-1.q3\\n"}'),
        ]
        for reason, text in cases:
            with self.subTest(text=text):
                with self.assertRaises(ResultError) as caught:
                    parse_result(text)
                self.assertEqual(caught.exception.reason, reason)


if __name__ == '__main__':
    unittest.main()

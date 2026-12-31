"""The conductor of a flow (Story 4): the stages of `AP flow conduct --flow <flow>`.

A detached driver process runs the stages of a flow with no worker and no chat. `flowcmd` starts
it through `conductlaunch` when a flow gets its kind. A SIMPLE flow goes to `conductsimple`
(Story 15). These are the stages of a COMPLEX flow:

    design session ──► prompts (conductprompt) ──► done with the result line
         │                                              │
         │ no result line, no file, failed or stopped    ▼
         ▼                                         design check ──► not ready: design-format
    driver question: Stop the flow |                    │ ready                decision model
                     Start the design again             ▼
                                            epic-explain.md, design-review question
                                                        │ yes            │ no, cancelled
                                                        ▼                ▼
                                                  design start      the stop path
                                                        │           (record stopped)
                                                        ▼
                                    the step `stories` (conductstory): the plan and the run of
                                    each ready story, then its publish, CI wait and merge, and
                                    the epic pull request (conductend); the record `done` when
                                    each story ended and the epic step is done

Note: each box is one step of the record `conductor.json` (conductrec). A conductor that starts
again reads the record first and continues at the same step.

Rules:
- `conductentry` owns the process: its lock `conductor.lock`, and the answers `busy` and `idle`.
- It holds the claim of the label `driver` (stage `design`, then `design-review`; in the step
  `stories` `plan` or `run`) and its lease, and the `worker.json` watch lease of the design
  session or of each story session (`conductlease`), so `flow next` shows no lost worker.
- The step `stories` comes right after the driver question in `step`: the record still holds the
  design-review question and the `ready` verdict, and the design review must not run again.
- Each step finds its earlier work first: the design session of the flow that `superseded` does
  not name, the decision of the epic file and the session, the design-review question of the
  same revision and an open driver question with the same text. A kill between a start and the
  record write starts nothing twice. `design start` is journaled.
- A start by the watchdog (`conductwatch`) continues at the step of the record: the same design
  session (also after its resume), prompts, decisions and review question. It runs `design start`
  only when its journal has not finished (`designstart.finished`).
- It never guesses a file: a session that ends with no result line or no file gets one driver question.
- A flow that no chat watches still ends (Story 14): each pass of an active flow runs
  `qnudge.unwatched`. With no live `flow next` and no watch in the watch gap, it starts the
  timer of the head question, and the sweep takes its recommendation at the deadline.
- Each open question has a last deadline (`answer_wait`), also one with no recommendation or with no
  timer: each pass runs `askdeadline.expire` first.
- The process of a quiet flow ends. One exception: after `flow stop --after-task` it stays while a
  live runner waits on a question of the queue (`runner_waits`), and `qnudge.unwatched` runs.
- The stop path saves the continuation point (`conductrec.save_point`), writes the record `stopped`,
  releases the claim and the lease, and only then calls `flowcmd.stop_flow`, which waits for no
  active claim. Only an answer `by user` runs it for a question of the design stage (`conductstop`,
  Story 14).
- The answer `Keep the flow paused` to the question of a stopped run calls `pause`. A `pausing` flow
  ends the process too, with the record as it is, and `flowcmd.settle_stop` makes it `paused`.
- Each active pass looks at the report model first (`reportmodel.watch`), but not in the end pass.
- A process of the end pass (`endpass`, `--by end-pass`) has the field `given_up` from its start, so
  each pass does the end of the flow only. After a requeue, the same process goes on as the conductor.
- The questions of the design stage recommend the option that goes on. A timer takes it one time for
  each question (`taken` of the record). When the same thing fails again, `ask` asks no question. The
  design stage then has no result, and the flow ends `done`, `incomplete` (`conductgiveup`). A text
  prompt of the design session that nobody answered ends the same way.

Layer: it imports `askdeadline`, `changeapply`, `common`, `conductanswer`, `conductgiveup`,
`conductheal`, `conductlaunch`, `conductlease`, `conductprompt`, `conductrec`, `conductsimple`,
`conductstop`, `conductstory`, `decide`, `design`, `designsession`, `designstart`, `epicexplain`, `flowcmd`,
`flowdone`, `flowend`, `flowresume`, `flows`, `guard`, `qnudge`, `questions`, `reportmodel`, `retry`,
`simpleend`, `simplestory`, `watch` and `watchdogjob`. Only `conductentry` imports it.
"""
import contextlib
import io
import os
import sys
import time

from . import (
    askdeadline, changeapply, common, conductanswer, conductgiveup, conductheal, conductlaunch,
    conductlease, conductprompt, conductrec, conductsimple, conductstop, conductstory, decide, design,
    designsession, designstart, epicexplain, flowcmd, flowdone, flowend, flowresume, flows, guard,
    qnudge, questions, reportmodel, retry, simpleend, simplestory, watchdogjob)
from .watch import answer_pending

LABEL = conductrec.LABEL        # the claim and lease label of the conductor: `driver`
POLL_S = float(os.environ.get('AUTOPILOT_CONDUCT_POLL_S', 2))
# how long a quiet flow waits for the model of a change request that does not stop yet: longer than
# `sessionlaunch.REGISTER_WAIT_S`, the time in which a supervisor may still register
END_WAIT_S = 90
FORMAT_EVENT = 'design-format'
RESULT_EVENT = 'design-written'  # the event of the result line of a design session
ENDED = ('done', 'failed', 'stopped')
STOP_FLOW, TRY_AGAIN, DESIGN_AGAIN = 'Stop the flow', 'Try again', 'Start the design again'
REJECTED = 'epic rejected'
DESIGN_DRAFT = ('draft', conductprompt.DESIGN.draft_key, 'answered')  # kind, decision, state
DECISION_STOPPED = conductprompt.STOP_REASON
ASK_KEY = conductprompt.DRIVER_KEY  # the decision key of a driver question of the conductor
ERROR_CHARS = conductprompt.ERROR_CHARS


def ask_text(why, flow, sid=None):
    """The fixed text of a driver question of the conductor: ids only, no repository text."""
    if why == 'start':
        return (f'The conductor of flow {flow} could not start the design session. '
                'Stop the flow, or try again?')
    if why == 'design-start':
        return (f'The conductor of flow {flow} could not run design start for the accepted '
                'epic. Stop the flow, or try again?')
    return (f'The design session {sid} of flow {flow} ended with no epic file to check. '
            'Stop the flow, or start the design again?')


GO_ON = 2  # the number of the option that goes on: each question of ASKS recommends it
ASKS = {  # why: (options, reason)
    'start': ([STOP_FLOW, TRY_AGAIN],
              'the design session did not start; the flow decision log has the reason'),
    'design-start': ([STOP_FLOW, TRY_AGAIN],
                     'design start failed; the flow decision log has the reason'),
    'recovery': ([STOP_FLOW, DESIGN_AGAIN],
                 'the driver never guesses the epic file; a new design session starts again'),
}


note = conductprompt.note
session_folder = conductprompt.session_folder
find_question = conductprompt.find_question
chosen = conductprompt.chosen


def result_line(sdir, st):
    """True when the design session printed its result line (the `design-written` event)."""
    events = common.read_jsonl(sdir / 'events.jsonl') or st.get('events') or []
    return any(e.get('kind') == RESULT_EVENT for e in events)


def design_sessions(flow, superseded=()):
    """The ids of the design sessions of the flow, oldest first: each first session of a chain
    (a resume has `restore_from`), and not one that `superseded` names."""
    metas = guard.session_metas()
    out = []
    for s in flows.flow_sessions(flow):
        meta = metas.get(s['session']) or {}
        if meta.get('kind') == 'plan' and meta.get('mode') == 'design' \
                and not meta.get('restore_from') and s['session'] not in superseded:
            out.append(s['session'])
    return out


def format_subject(rec):
    return {'file': rec['check']['file'], 'session': rec.get('design_session')}


def find_format(flow, subject, after=None):
    """The ref of the newest `design-format` decision of this file and design session after the
    decision ref after, or None: a kill can come between a start and the record write."""
    return conductprompt.newest_decision(
        flow, FORMAT_EVENT, {k: v for k, v in subject.items() if v},
        decide.parse_ref(after)[1] if after else None)


def format_text(rel, check, answered=None):
    """The event text of a `design-format` job: the file and the problems of `design check`.

    answered: the critical question of the last decision and its answer, (question, answer):
    the new decision follows that answer. A question that the timer answered (`by auto`) is not
    in the user rules of the job, so the text carries it."""
    lines = [f'The epic {rel} fails design check (verdict {check.get("verdict")}).',
             'Fix the format of the epic. Never change its scope, stories or dependencies.']
    lines += [f'- {common.one_line(p)}' for p in check.get('problems') or []]
    if answered:
        question, answer = (common.one_line(t)[:ERROR_CHARS] for t in answered)
        lines += [f'The last decision asked: {question}', f'The answer: {answer}',
                  'Follow this answer. It can allow the one change that it names.']
    return '\n'.join(lines)


class Conductor:
    """One conductor process of one flow; `run` returns its result."""

    def __init__(self, flow, by='user'):
        self.flow, self.by = flow, by
        self.leases = conductlease.Leases(flow, LABEL)  # the claim, its lease, the watch leases
        self.end_held = None  # ((request, head), time) of an epic end that had to wait

    # the process ----------------------------------------------------------------------------

    def run(self):
        # the state stays (a restart can wait on a question); a start that is not by the
        # watchdog or the end pass ends a refusal
        fresh = {} if self.by in conductlaunch.KEEPS else {'refused': None, 'restarts': 0}
        conductrec.update(self.flow, pid=os.getpid(), token=common.own_token(), **fresh)
        watchdogjob.session_start(common.flow_dir(self.flow))  # it restarts a lost conductor
        kind = (flows.load_flow(self.flow) or {}).get('kind')
        note(self.flow, f'the conductor started (by {self.by})',
             'it ends the flow and runs no stage' if self.by == conductlaunch.END
             else simplestory.DRIVER_RUNS.get(kind))
        reportmodel.begin_conductor(self.flow)
        self.leases.hold('flow conduct')
        try:
            while True:
                out = self.step()
                if out is not None:
                    return out
                time.sleep(POLL_S)
        finally:
            self.leases.close()

    def result(self, state, **extra):
        return {'flow': self.flow, 'conductor': state, **extra}

    def step(self):
        """One pass: None to go on, else the result of the process."""
        info = flows.load_flow(self.flow)
        if info is not None:
            retry.flush(self.flow)  # a problem note that a kill stopped
        if info is None or info.get('state') in flows.QUIET_STATES:
            rec = (info and conductrec.read(self.flow)) or {}
            if rec.get('design_session'):  # stop --after-task: the session can still wait
                conductprompt.unhold(self.flow, guard.newest(rec['design_session']), rec)
            conductstory.unhold(self.flow, rec)
            self.end_changes()  # a stopping flow refuses its open changes
            if (info or {}).get('state') == 'pausing':
                flowcmd.settle_stop(self.flow)  # `paused` when no runner of it is left
            if (info or {}).get('state') == flows.DONE:  # `AP publish` ends a flow with a question
                questions.cancel(self.flow)  # nobody acts on an answer now
                reportmodel.halt(self.flow)  # nor on the text of a model with no supervisor
                if info.get(flowdone.FINAL) and rec and rec.get('state') not in conductrec.FINAL:
                    # its request still has the list of problems
                    if simplestory.is_simple(info):
                        return conductsimple.close(self)
                    if not flowend.settle(self.flow):
                        return None  # the write on the host waits for its next try
                if rec and rec.get('state') not in conductrec.FINAL and \
                        flowdone.end_record(self.flow):  # a run can open the flow: go on then
                    self.leases.release()  # a kill came after the end of the flow
            if self.runner_waits(info):  # stop --after-task: the queue still needs its timer
                qnudge.unwatched(self.flow)
                return None
            return self.result('quiet', reason=f"the flow is {(info or {}).get('state')}")
        rec = conductrec.read(self.flow) or conductrec.update(self.flow)
        if rec['state'] in conductrec.FINAL:
            return self.result(rec['state'])
        if not rec.get('refused'):
            reportmodel.watch(self.flow)
        if rec.get('given_up'):  # before each start and question: the flow has its end only
            return simpleend.end(self, rec, info) if simplestory.is_simple(info) \
                else flowend.end(self, rec['given_up'])
        askdeadline.expire(self.flow)  # first: a question whose time is over is not shown any more
        qnudge.unwatched(self.flow)  # no chat watches: the timer of the head runs all the same
        # a resume that a kill stopped, or a session that another command moved now
        if flowresume.RESUMING in info and flowresume.settle(self.flow):
            return None
        if simplestory.is_simple(info):
            return conductsimple.conduct(self, rec, info)
        if rec.get('ask'):
            return self.wait_ask(rec)
        if rec.get('step') == 'stories':  # before the review: its question and verdict stay
            changeapply.route(self, rec, info)  # before a story starts: its text gets the changes
            return conductstory.conduct(self, rec, info)
        if rec.get('step') == 'start':
            return self.start_epic(rec, info)
        if rec.get('review_qid') or (rec.get('check') or {}).get('verdict') == 'ready':
            return self.review(rec)
        if (rec.get('check') or {}).get('file'):
            return self.check(rec)
        return self.design(rec)

    def runner_waits(self, info):
        """True after `flow stop --after-task` while a live runner waits on a question of the
        queue. The queue holds the safety deadline of its prompt, so with no watcher only this
        process starts the timer of the question."""
        if (info or {}).get('state') != 'stopping':
            return False
        live = {s['session'] for s in flows.flow_sessions(self.flow) if s['alive']}
        return any(q.get('session') in live and flows.takes_auto(info, q)
                   for q in flows.queue_of(flows.flow_questions(self.flow)))

    def epic_path(self, rel):
        return epicexplain.resolve_epic(self.flow, rel)

    # the design session ----------------------------------------------------------------------

    def design(self, rec):
        self.leases.claim('design')
        sid = rec.get('design_session')
        if not sid:
            found = design_sessions(self.flow, rec.get('superseded') or [])
            sid = found[-1] if found else self.start_session(rec)
            if sid is None:
                return None  # the start failed: the driver question waits
            conductrec.update(self.flow, design_session=sid, stage='design', step='session')
            rec = conductrec.read(self.flow)
        newest = guard.newest(sid)
        sdir = session_folder(newest)
        st = common.read_json(sdir / 'state.json', {}) or {}
        self.leases.watch_set([newest])  # a resume replaces the old session
        status = st.get('status') or conductheal.gone(self.flow, newest)
        waiting = st.get('waiting') if status == 'waiting' else None
        conductprompt.catch_up(self.flow, rec, newest, waiting)
        if self.draft_rejected(rec):
            return self.stop(REJECTED)
        if changeapply.to_design_session(self.flow, sid, newest, waiting, rec):
            return None  # the draft got the change requests of the user, not a queue question
        if waiting and not answer_pending(sdir, st):
            out = conductprompt.handle(self.flow, newest, waiting, rec)
            if out.get('did') == 'stop':  # only the user stops the flow
                action = conductgiveup.prompt_action(self.flow, None, out['prompt']) \
                    if out.get('prompt') else None
                return conductstop.stop_story(self, None, out.get('reason') or DECISION_STOPPED,
                                              find_question(self.flow, out.get('qid')),
                                              by=out.get('by'), action=action)
            return None
        if status == 'done':
            rel = st.get('epic_file')
            if not (result_line(sdir, st) and rel and self.epic_path(rel).is_file()):
                return self.ask(rec, 'recovery', sid)
            conductrec.update(self.flow, step='check',
                              check={'file': rel, 'verdict': None, 'decision': None})
            note(self.flow, f'the design session {newest} wrote the epic {rel}',
                 'the result line of the design session')
            return None
        if status in ('failed', 'stopped', conductheal.GONE):
            return self.ask(rec, 'recovery', sid)
        return None

    def start_session(self, rec):
        """Start the design session of the flow task; its id, or None when it did not start (one
        driver question then, not a crash loop)."""
        info = flows.load_flow(self.flow) or {}
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                sid = designsession.start_create(self.flow, info.get('task') or '',
                                                 list(info.get('cli_args') or ()),
                                                 None, False, report=False)
        except (SystemExit, flows.FlowError, common.LockTimeout) as exc:
            problem = conductprompt.problem_of(exc, out.getvalue())
            sys.stdout.write(out.getvalue())
            note(self.flow, 'the conductor could not start the design session', problem)
            self.ask(rec, 'start')
            return None
        sys.stdout.write(out.getvalue())
        note(self.flow, f'the conductor started the design session {sid}',
             'the design stage of the flow')
        return sid

    def draft_rejected(self, rec):
        """True when the user answered a draft question of the design session `reject`."""
        for value in (rec.get('handled') or {}).values():
            if not questions.QID_RE.fullmatch(str(value)):
                continue
            q = find_question(self.flow, value) or {}  # the design draft, not a plan draft
            if (q.get('kind'), q.get('decision'), q.get('state')) == DESIGN_DRAFT \
                    and (q.get('answer') or {}).get('action') == 'reject':
                return True
        return False

    # the design check ------------------------------------------------------------------------

    def check(self, rec):
        """`design check` of the written epic; a not-ready epic goes to a decision model."""
        chk = dict(rec['check'])
        path = self.epic_path(chk['file'])
        if not path.is_file():
            return self.ask(rec, 'recovery', rec.get('design_session'))
        ref, answered = chk.get('decision'), None
        if ref:
            view = decide.advance(ref)
            if view.get('state') == decide.UNRECOVERED:
                return conductstop.unrecovered(self, None, ref, view, DECISION_STOPPED,
                                               lambda found: self.format_gave_up(rec, found))
            if view.get('state') not in decide.ENDED:
                return None
            if view.get('outcome') == 'gave-up':
                return self.format_gave_up(rec, view)
            if view.get('outcome') == 'asked':
                q = find_question(self.flow, view.get('qid'))
                if q is not None and flows.unanswered(q):
                    return None  # the critical question of the model waits for the user
                if chosen(q):
                    answered = (q.get('question') or '', chosen(q))
        verdict = design.check_design(path, full=True)
        if verdict['verdict'] == 'ready':
            conductrec.update(self.flow, step='explain', check=dict(chk, verdict='ready'))
            return None
        subject = format_subject(rec)
        new = find_format(self.flow, subject, after=ref) \
            or self.start_format(subject, verdict, answered)
        if new is None:
            return self.result('quiet', reason='the flow is quiet')
        conductrec.update(self.flow, step='check',
                          check=dict(chk, verdict=verdict['verdict'], decision=new))
        if ref:
            note(self.flow, f'decision {new} replaces decision {ref}',
                 'the epic still fails design check', decision=new)
        return None

    def start_format(self, subject, verdict, answered=None):
        view = decide.start(self.flow, FORMAT_EVENT,
                            format_text(subject['file'], verdict, answered), subject)
        return view['ref'] if view else None

    def format_gave_up(self, rec, view):
        """The `design-format` decision gave up: wait for its driver question, then start one
        new decision (`Try the decision again`) or run the stop path."""
        q = find_question(self.flow, view.get('driver_question'))
        if q is not None and flows.unanswered(q):
            return None
        if not conductstop.retry(self.flow, None, q, view):  # only the user stops the flow
            return conductstop.stop_story(self, None, DECISION_STOPPED, q)
        chk, subject = dict(rec['check']), format_subject(rec)
        verdict = design.check_design(self.epic_path(chk['file']), full=True)
        new = find_format(self.flow, subject, after=view['ref']) \
            or self.start_format(subject, verdict)
        if new is None:
            return self.result('quiet', reason='the flow is quiet')
        conductrec.update(self.flow, check=dict(chk, decision=new))
        note(self.flow, f"decision {new} replaces decision {view['ref']}",
             f"the answer to the driver question {view.get('driver_question')}: "
             f'{conductprompt.RETRY}', decision=new)
        return None

    # the design review -----------------------------------------------------------------------

    def review(self, rec):
        """Write the explanation, ask the design-review question once and act on its answer."""
        self.leases.claim('design-review')
        rel = rec['check']['file']
        path = self.epic_path(rel)
        explain = rec.get('explain')
        if not explain:
            explain = epicexplain.write_explain(self.flow, rel)
            conductrec.update(self.flow, explain=explain, stage='design-review', step='review')
        qid = rec.get('review_qid') or self.find_review(path)
        if qid is None:
            if not path.is_file():
                return self.ask(rec, 'recovery', rec.get('design_session'))
            if decide.flow_quiet(self.flow):  # right before: questions.add reopens a done flow
                return self.result('quiet', reason='the flow is quiet')
            qid = questions.add(**epicexplain.design_question(self.flow, rel, explain))['qid']
        if rec.get('review_qid') != qid:
            conductrec.update(self.flow, review_qid=qid, stage='design-review', step='review',
                              state='waiting')
            note(self.flow, f'asked the design-review question {qid}',
                 'the epic passed design check', question=qid)
        q = find_question(self.flow, qid)
        if q is not None and flows.unanswered(q):
            return None
        if chosen(q) == 'yes':
            conductrec.update(self.flow, step='start', state='running')
            return None
        return self.stop(REJECTED)

    def find_review(self, path):
        """The qid of the design-review question of this revision of the epic, or None."""
        try:
            blob = design.blob_hash(path.read_bytes())
        except OSError:
            return None
        old = conductrec.superseded(self.flow)
        for q in flows.flow_questions(self.flow):
            if q.get('from') == epicexplain.SENDER and q.get('question') == epicexplain.QUESTION \
                    and (q.get('design_review') or {}).get('blob') == blob \
                    and q.get('state') not in ('cancelled', 'stale') and q['qid'] not in old:
                return q['qid']
        return None

    def start_epic(self, rec, info):
        """`design start` of the accepted epic (journaled), then the step `stories`."""
        rel = rec['check']['file']
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):  # a restart after its end runs it no more
                if not designstart.finished(self.flow, rel):
                    designstart.start_epic(self.flow, rel, cwd=info.get('repo'))
        except (SystemExit, flows.FlowError, common.LockTimeout) as exc:
            problem = conductprompt.problem_of(exc, out.getvalue())
            note(self.flow, 'design start failed', problem)
            if self.changed_since_review(rel, info):
                return self.review_again(rel)
            return self.ask(rec, 'design-start')
        self.leases.release()  # the design claim; the story stages claim again
        conductrec.update(self.flow, state='running', stage='stories', step='stories')
        note(self.flow, 'the conductor ran design start: the stories are ready',
             'the user accepted the epic')
        return None

    def changed_since_review(self, rel, info):
        """True when the epic file differs from the revision that the user accepted: `design
        start` refuses it, and `Try again` would fail the same way."""
        accepted = (info.get('accepted_design') or {}).get('blob')
        try:
            data = self.epic_path(rel).read_bytes()
        except OSError:
            return False
        return bool(accepted) and design.blob_hash(data) != accepted

    def review_again(self, rel):
        """The epic changed after the yes: check it again and ask the design-review question
        for the new revision (`find_review` finds none for it)."""
        conductrec.update(self.flow, step='check', state='running', explain=None,
                          review_qid=None, check={'file': rel, 'verdict': None, 'decision': None})
        note(self.flow, f'the epic {rel} changed after its approval',
             'the conductor checks it again and asks the design-review question again')
        return None

    # the driver questions of the conductor and the stop path -------------------------------

    def ask(self, rec, why, sid=None):
        """Ask the driver question `why` once (an open one with the same text is reused). When a timer
        took its option before, no question comes, and the next pass ends the flow."""
        if conductrec.is_taken(conductrec.read(self.flow), None, why):
            return conductgiveup.give_up(self, None, f'{ASKS[why][1]}; {conductgiveup.AGAIN}', why)
        qid = conductprompt.driver_question(self.flow, ask_text(why, self.flow, sid), *ASKS[why],
                                            recommend=GO_ON)
        if qid is None:
            return self.result('quiet', reason='the flow is quiet')
        conductrec.update(self.flow, state='waiting', ask={
            'qid': qid, 'why': why, 'session': sid, 'newest': sid and guard.newest(sid)})
        return None

    def wait_ask(self, rec):
        """Act on the answer to the driver question of the conductor. `newest` of the question is
        the design session that ended: a newer one of its chain clears it. The answer of a timer or
        a cancel does not count then."""
        ask = rec['ask']
        q = find_question(self.flow, ask.get('qid'))
        waits, by = q is not None and flows.unanswered(q), conductanswer.by_of(q)
        ended = ask.get('newest')
        newer = ended and guard.newest(ended)
        if newer != ended and by != 'user':
            # the user resumed the session (AP resume) and gave no answer: the question is moot
            why = f'the session {newer} replaced the session {ended}'
            if waits:
                questions.cancel(self.flow, why, qid=ask['qid'])
            conductrec.update(self.flow, ask=None, state='running')
            note(self.flow, f"the driver question {ask.get('qid')} is cancelled", why,
                 question=ask.get('qid'))
            return None
        if waits:
            return None
        answer = chosen(q)
        if conductanswer.free_text(q, answer):  # a free reply counts as the other option
            answer = DESIGN_AGAIN if ask.get('why') == 'recovery' else TRY_AGAIN
        if answer not in (TRY_AGAIN, DESIGN_AGAIN):  # only the user stops the flow
            return conductstop.stop_story(
                self, None, f"the driver question {ask.get('qid')}: {answer or 'no answer'}", q)
        if answer == DESIGN_AGAIN:
            changeapply.reopen_design(self.flow)  # the new session has to get them too
        with conductrec.edit(self.flow) as saved:
            if answer == DESIGN_AGAIN:
                old = ask.get('session')
                if old and old not in saved['superseded']:
                    saved['superseded'].append(old)
                saved.update(design_session=None, handled={}, check=None, explain=None,
                             review_qid=None, stage='design', step=None)
            saved.update(ask=None, state='running')
            conductrec.answered(saved, None, ask.get('why'), by)
        note(self.flow, f"the answer to the driver question {ask.get('qid')}: {answer}",
             'the conductor goes on', question=ask.get('qid'))
        return None

    def stop(self, reason):
        """The stop path: the record `stopped`, the claim and the lease released, then `flow
        stop`. A kill before `flow stop` leaves a `stopped` record: nothing restarts it, and
        `flow recover` or a second `flow stop` ends the flow."""
        conductrec.save_point(self.flow)
        conductrec.update(self.flow, state='stopped', step='stop', stop_reason=reason)
        self.leases.end_all()
        self.leases.release()
        try:
            flowcmd.stop_flow(self.flow, by='autopilot', reason=reason)
        except (flows.FlowError, common.LockTimeout) as exc:
            note(self.flow, 'the conductor could not stop the flow', common.one_line(exc))
        self.end_changes()
        return self.result('stopped', reason=reason)

    def pause(self, reason):
        """`flow pause` for an answer of the owner. The result of the process: the pass of a flow
        that is held. None when the pause was refused: the next pass asks again."""
        try:
            flowcmd.pause_flow(self.flow, reason=reason)
        except (flows.FlowError, common.LockTimeout) as exc:
            note(self.flow, 'the conductor could not pause the flow', common.one_line(exc))
        return self.step() if decide.flow_quiet(self.flow) else None

    def end_changes(self):
        """End the batches of change requests of a quiet flow: no later pass does it. A model that
        does not stop in END_WAIT_S keeps its batch in the record, and its plan stays as it is: the
        flow stays `stopping`, and the next `settle_stop` tries again. That one waited for this end
        too, so it runs here once more."""
        owed, end = flowcmd.open_batch(self.flow), time.monotonic() + END_WAIT_S
        while True:
            info = flows.load_flow(self.flow) or {}
            if info.get('state') not in flows.QUIET_STATES:
                return
            if not changeapply.route(self, conductrec.read(self.flow), info):
                break
            if time.monotonic() >= end:
                return
            time.sleep(POLL_S)
        if owed:
            flowcmd.settle_stop(self.flow)

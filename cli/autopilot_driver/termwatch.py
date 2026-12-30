"""The terminal watcher of a flow (`flow watch`, `flow start --watch`): it does in a terminal what
the chat does in the skill. It asks the questions, shows the progress and prints the final report.

    terminal ──► reader thread ──┐                  ┌── poll thread ◄── flow_next (the queue,
      ▲                          ▼                  ▼                   the sessions, the lease)
      │                        one queue of events
      │                                 │
      └── print ◄── main loop ◄─────────┘ ──► question shown, the typed answer, the triage

Note: the main loop alone prints and answers, one event at a time. So the watch goes on while the
terminal waits for a reply.

- The poll thread waits after each report until the main loop handled it: the next call then finds
  the question marked as shown. It holds no lock in that time, so a chat can take the flow over while
  the output of the terminal stands still.
- The reader thread is a daemon that nothing joins: a blocked `readline` ends with the process.
- A typed line goes to the question that was on the screen when the user typed it (`asked`), never to
  the next one: the reader thread puts the question on each line, and a half-typed line goes away
  before another question is printed.
- `stop` ends the poll thread with no write. Only then the main thread ends the lease, when it is
  still the own one.

The end of a watch is its exit code: 0 for a done flow, for `Ctrl+C` and for a takeover; 1 for a
stopped or paused flow, for an epic that cannot start and for an epic that ended with a story that is
not done.

Layer: it imports `conductrec`, `flowcmd`, `flowdone`, `flows`, `flowtext`, `flowwatch`, `qshow`,
`questions`, `report`, `termlease`, `termreport` and `termtext`.
"""
import contextlib
import os
import queue
import re
import shutil
import sys
import threading

try:
    import termios
except ImportError:  # Windows
    termios = None

from . import (
    common, conductrec, flowcmd, flowdone, flowwatch, qshow, questions, report, termlease,
    termreport, termtext)
from .flows import (
    DONE, flow_questions, FlowError, load_flow, PENDING, QUIET_STATES, requeue_command, require_flow,
    unanswered)
from .flowtext import news_lines, place_parts, wake_lines

TERM_POLL_S = float(os.environ.get('AUTOPILOT_TERM_POLL_S', 30))  # the longest `flow_next` call
EVENT_WAIT_S = 0.5  # one wait of the main loop: Windows gives a Ctrl+C only between two waits
CLOSE_S = 3  # a poll that needs longer to end (a busy lock) gets a line on the screen
ENDS = (DONE, 'stopped', 'paused')  # the states that end the watch with the final report
PROMPT = '> '
# the events of the main loop
REPORT, LINE, NO_INPUT, INTERRUPT, TAKEOVER, FAILED = (
    'report', 'line', 'no input', 'interrupt', 'takeover', 'failed')
# a command in a text for the chat: `AP` is the short name of the launcher in the skill
CHAT_COMMAND_RE = re.compile(r'\bAP (?=(?:flow|resume|stop|question|design|publish|run|side) )')

# the triage question of the chat ("Start the Flow" in `orchestrator.md`), with a fixed reason
TRIAGE = {
    'sender': 'orchestrator', 'question': 'One story or an epic?', 'decision': 'triage',
    'options': ['One story: one plan, one run, one pull request',
                'An epic: a design with stories, each with its own plan and pull request'],
    'recommend': 1,
    'reason': 'one plan is enough for most tasks, and no model judged the size of this one'}


def triage_step(flow):
    """The next step of a flow with no kind, from the triage items of its queue: None, or the result
    of `flowcmd.set_kind`, or {'refused': why}.

    no item            add the question; the poll shows it
    an open item       nothing: the poll shows it
    an answered item   record the kind. Who answered does not matter: a user, or the deadline

    The queue is the only record, so a watcher that a kill stopped after the answer goes on here, also
    between the kind and the start of the conductor (`flowcmd.interrupted_start`)."""
    info = require_flow(flow)
    if info.get('state') in QUIET_STATES:
        return None
    items = [q for q in flow_questions(flow) if q['decision'] == 'triage']
    answer = next((q['answer']['summary'] for q in reversed(items) if q.get('answer')), None)
    kind = flowcmd.answered_kind(answer) if answer else None
    if info['kind'] != PENDING and not (kind and flowcmd.interrupted_start(flow, kind)):
        return None
    if any(unanswered(q) for q in items):
        return None
    if not kind:
        questions.add(flow, **TRIAGE)
        return None
    try:
        return flowcmd.set_kind(flow, kind, reason=answer)
    except FlowError as exc:
        if (load_flow(flow) or {}).get('kind') != PENDING:
            return None  # the chat recorded it in this moment
        return {'refused': str(exc)}


def unfinished(flow):
    """The stories that are not done, {id: state}, of an epic that ended: its flow is `done`, or an
    older conductor ended and left the flow `active`. Else {}. The record is read first: a conductor
    ends the flow before it."""
    record = (conductrec.read(flow) or {}).get('state')
    info = load_flow(flow) or {}
    if info.get('kind') != 'complex' or info.get('state') != DONE and (
            record != 'done' or info.get('state') in QUIET_STATES
            or flowdone.live_sessions(flow)):  # the user resumed a run
        return {}
    return {sid: step.get('state') for sid, step in (info.get('steps') or {}).items()
            if step.get('state') != 'done'}


class Watcher:
    """One terminal that watches one flow. `run` gives the exit code."""

    def __init__(self, flow, source=None, out=None, poll_s=None):
        self.flow = flow
        self.source = sys.stdin if source is None else source
        self.out = sys.stdout if out is None else out
        self.poll_s = TERM_POLL_S if poll_s is None else poll_s
        self.me = {'pid': os.getpid(), 'owner': termlease.owner_id()}
        self.again = f'autopilot flow watch --flow {flow}'
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.handled = threading.Semaphore(0)  # one release for each report that was handled
        self.poller = threading.Thread(target=self.poll, name='flow-watch-poll')
        self.reader = threading.Thread(target=self.read, name='flow-watch-read', daemon=True)
        self.asked = None  # the question that a typed line answers
        self.last = None  # the question that was printed last, also when it is closed
        self.told = set()  # the closed questions that a reply of the user met
        self.place = None  # the last (kind, stage) on the screen
        self.input = True  # False after the end of the input

    # --- the two helper threads

    def poll(self):
        """The poll thread: each report of the flow becomes an event. The first call takes the lease
        and returns at once, so the screen shows where the flow is. A later one keeps the lease and
        waits for news."""
        keep = False
        try:
            while not self.stop.is_set():
                out = flowwatch.flow_next(self.flow, self.poll_s if keep else 0,
                                          owner=self.me['owner'], keep=keep, stop=self.stop)
                if out is None or out == flowwatch.TAKEN:  # or `stop`: then nobody reads the event
                    self.events.put((TAKEOVER, None))
                    return
                keep = True
                self.events.put((REPORT, out))
                self.handled.acquire()
        except BaseException as exc:  # the main loop raises it: a watch with no poll must not go on
            self.events.put((FAILED, exc))

    def read(self):
        """The reader thread: each typed line becomes an event, with the question that it answers."""
        end = NO_INPUT
        try:
            for line in iter(self.source.readline, '') if self.source is not None else ():
                self.events.put((LINE, (self.asked, line)))
        except KeyboardInterrupt:
            end = INTERRUPT
        except (OSError, ValueError):  # a closed input, or bytes that are no text
            pass
        self.events.put((end, None))

    # --- the main loop

    def run(self):
        """Watch the flow until its end, a takeover or Ctrl+C: the exit code."""
        try:
            code = self.start()
            while code is None:
                code = self.handle(*self.next_event())
            return code
        except KeyboardInterrupt:
            self.close()
            waits = (load_flow(self.flow) or {}).get('kind') == PENDING
            self.say('The watch ended. ' + ('The flow waits for its kind: one story or an epic.'
                                            if waits else 'The flow goes on.'),
                     f'To watch it again, run {self.again}')
            return 0
        finally:
            self.close()

    def start(self):
        """Start the two threads. A flow that ended has only its report, and an epic that cannot
        start has only its refusal: the exit code then."""
        state = require_flow(self.flow).get('state')
        code = self.finish(state) if state in ENDS or unfinished(self.flow) else self.triage()
        if code is None:
            who = termlease.holder(self.flow)
            if who['live']:  # the first poll takes the lease from it
                self.say(termlease.attach_text(who))
            self.poller.start()
            self.reader.start()
        return code

    def next_event(self):
        while True:
            with contextlib.suppress(queue.Empty):
                return self.events.get(timeout=EVENT_WAIT_S)

    def handle(self, event, value):
        """The exit code after an event, or None: the watch goes on."""
        if event == REPORT:
            code = self.on_report(value)
            if code is None:  # else `close` lets the poll thread go, after `stop`
                self.handled.release()
            return code
        if event == LINE:
            return self.on_line(*value)
        if event == TAKEOVER:
            return self.taken_over()
        if event == INTERRUPT:
            raise KeyboardInterrupt
        if event == FAILED:
            raise value
        self.input = False
        self.say('The input ended, and the watch goes on. A question with a default takes its '
                 'recommended answer at its deadline.')
        return None

    def close(self):
        """Stop the poll thread, then end the lease. A second Ctrl+C does not stop this. The news of
        a report that the main loop did not handle is printed: its cursors have moved already."""
        if self.poller.ident is None:  # no watch began, so there is no lease
            return
        self.asked = None
        self.stop.set()
        self.handled.release()
        told = False
        while self.poller.is_alive():
            with contextlib.suppress(KeyboardInterrupt):
                self.poller.join(CLOSE_S)
                if self.poller.is_alive() and not told:
                    told = True
                    self.say('The watch ends after its last check of the flow. Please wait.')
        flowwatch.end_watch(common.flow_dir(self.flow), self.me)
        with contextlib.suppress(queue.Empty):
            while True:
                event, value = self.events.get_nowait()
                if event == REPORT:
                    self.news(value)

    # --- what an event does

    def on_report(self, out):
        """Show a report of `flow_next`: the news first, then the question."""
        self.news(out)
        if out['state'] in ENDS or unfinished(self.flow):
            return self.finish(out['state'])
        if out['question']:
            self.ask(out['question'])
        return self.triage() if out['kind'] == PENDING else None

    def news(self, out):
        """Print what is new in a report."""
        closed = [q for q in out['closed'] if q['qid'] not in self.told or q.get('accept_error')]
        if self.asked in [q['qid'] for q in closed]:
            self.asked = None
        lines, place = [], (out['kind'], out['stage'])
        if place != self.place:
            self.place = place
            lines.append(' · '.join(place_parts(out)))
        lines += news_lines(dict(out, closed=closed))
        lines += wake_lines(dict(out, wake_to_arm=None))
        if lines:
            self.say(*lines)

    def ask(self, q):
        """Print a question. `question shown` starts its timer, the first time only, and gives the
        text with the recommended answer and the time of the default."""
        qid = q['qid']
        if q['reminder'] and qid == self.asked:
            self.say(f'Reminder: question {qid} still waits for you. '
                     + qshow.default_line(q['default_in_s']))
            return
        try:
            text = questions.shown(qid)['text']
        except FlowError as exc:  # it was closed in this moment
            self.asked = None
            self.say(str(exc))
            return
        if qid != self.last:
            self.drop_typed()
        self.asked = self.last = qid
        self.say('', text)

    def drop_typed(self):
        """Drop a half-typed line: it was for an older question. Windows has no call for this."""
        if termios and self.source is not None:
            with contextlib.suppress(AttributeError, OSError, ValueError, termios.error):
                termios.tcflush(self.source.fileno(), termios.TCIFLUSH)

    def on_line(self, qid, line):
        """Send a typed line to its question: the one on the screen when the user typed it."""
        if qid is None or qid != self.asked:
            self.say('No question is open: the line was not used.' if self.asked is None else
                     f'The line was typed before question {self.asked}: it was not used.')
            return None
        held = common.read_json(common.flow_dir(self.flow) / 'watcher.json', {}) or {}
        if termlease.lost(held, self.me):
            return self.taken_over()
        try:
            out = questions.answer_reply(qid, line, by='user')
        except FlowError as exc:  # it is answered already, or this answer cannot be sent yet
            if not any(q['qid'] == qid and unanswered(q) for q in flow_questions(self.flow)):
                self.close_question(qid)
            self.say(str(exc))
            return None
        if not out['understood']:
            self.say(f"The reply is not clear: {out['reason']}.", out['text'])
            return None
        if out['state'] == 'open' and not out.get('kept_answer'):  # `wait` or `never`
            self.say('You have more time. ' + qshow.default_line(out['default_in_s']))
            return None
        self.close_question(qid)
        self.say(*answer_lines(out))
        return self.triage() if out['decision'] == 'triage' else None

    def close_question(self, qid):
        self.asked = None
        self.told.add(qid)

    def triage(self):
        """Do the triage step. The exit code 1 after a refused kind: nothing can start before the
        user repairs the cause."""
        out = triage_step(self.flow)
        if not out:
            return None
        if 'refused' in out:
            self.say('The flow cannot start as an epic:', out['refused'],
                     f'After the repair, run {self.again}',
                     'To make it one story, run autopilot flow kind '
                     f'--flow {self.flow} --kind simple, and then {self.again}')
            return 1
        self.say('The flow starts as ' + ('one story.' if out['kind'] == 'simple' else 'an epic.'),
                 *conductor_lines(out))
        return None

    def taken_over(self):
        """Another watcher has the lease: this one answers nothing any more."""
        self.asked = None
        self.say(termlease.takeover_text(self.flow, termlease.holder(self.flow)))
        return 0

    def finish(self, state):
        """Print the final report, and mark the flow as reported. The exit code is 0 only for a flow
        that is done with no open problem."""
        self.asked = None
        self.say('', termreport.render(report.report_data(self.flow), load_flow(self.flow)))
        left = unfinished(self.flow)
        if left:
            self.say('The epic ended, but these stories are not done: '
                     + ', '.join(f'{sid} ({why})' for sid, why in left.items())
                     + '. Correct the cause, then queue a story again: '
                     + requeue_command(self.flow, '<id>'))
        flowdone.mark_flow(self.flow)
        whole = (load_flow(self.flow) or {}).get('result') != flowdone.INCOMPLETE
        return 0 if state == DONE and whole and not left else 1

    # --- the screen

    def say(self, *texts):
        """Print the texts above the prompt, with the commands of a terminal. No text can control
        the terminal.

        In a terminal it first clears the line of the cursor: the prompt, and what the user typed so
        far (the terminal keeps that for the Enter key). Spaces do it on each system."""
        terminal = self.out.isatty()
        if terminal:
            self.out.write('\r' + ' ' * ((shutil.get_terminal_size().columns or 80) - 1) + '\r')
        for text in texts:
            for line in text.split('\n'):
                line = CHAT_COMMAND_RE.sub('autopilot ', termtext.safe(line))
                self.out.write(line.rstrip() + '\n')
        if terminal and self.asked and self.input:
            self.out.write(PROMPT)
        self.out.flush()


def conductor_lines(out):
    """The line about a conductor that did not start. out: the result of `flowcmd.begin_flow` or
    `flowcmd.set_kind`."""
    problem = (out.get('conductor') or {}).get('error')
    return [f'Its conductor did not start ({problem}). The watchdog starts it again.'
            ] if problem else []


def answer_lines(out):
    """What happened to the answer of the user. out: the result of `questions.answer_reply`."""
    qid = out['qid']
    if out['state'] == 'stale':
        return [f"{qid} is stale, nothing sent: {out.get('stale_reason')}"]
    if out['state'] == 'open':
        return [f"The answer of {qid} is kept: {out['kept_answer']['summary']}. Its session is lost, "
                'and it gets the answer when it runs again.']
    lines = [f"{qid} is answered: {out['answer']['summary']}"]
    if out.get('accept_error'):
        lines.append(f"! {qid}: the epic was not accepted: {out['accept_error']}")
    return lines

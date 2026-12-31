"""`flow recover`: the one action that continues each lost part of a flow after a kill.

It reads flow.json, the sessions, the question queue and the open journals, and changes nothing,
with three exceptions. A decision model whose job names a gone plugin path gets a new `job.md` and starts
again (`decide.repair_flow`), and a flow whose conductor the watchdog gave up goes on to its end
(`endpass.look`). The command does both first, and `plan` then only reads. After it, each `blocked` item
that needs a step of the user gets its question (`recoverask`).
The work of a flow has parts: the flow itself (triage, the epic, the only story of a simple flow,
the final pull request) and each story of an epic. A part gets one item with one action, or
nothing. The first that fits counts:

    finish-op   an operation that a kill stopped: the same command again
    watch       a live session that nothing watches: the chat attaches with `AP next`
    resume      a lost or failed session (blocked: the user must do a step first, or stopped it)
    continue    the chat does the next step itself: the triage of a `pending` flow, or the start
                of a lost conductor (`AP flow conduct`)

The chat runs the command of each item itself: no chat worker runs a part of a flow.

The journal `final-request` (`prhost.final_request`) has no step and gives no item: the next publish
uses it. An unreadable one is a `blocked` item; it is last of `OPS`, so it hides no other item.

After an account switch (switchreport.FlowSwitch) the chat gets one more item, for the sessions
that still must move: their parts get none. The chat also gets the items of a kill in the question
queue or in `flow wake`, of a lost decision model, and of a side task (recoverchat). A decision
model (a session of kind decide) is no session of a part. A report model (kind report) gives no
item: nobody resumes it. A side task gives the action `side` (its result waits: `AP side show`, then
`AP side done`) or, when it is `running` with no sign of life, a `blocked` item. Both are fixed text
with ids; the plan writes nothing for them.

A complex or simple flow that its conductor runs (`conductrec.owns`: `AP flow conduct`, live, lost
or given up by the watchdog) gets no item for its parts: the claim `driver` is no chat worker. A
live or given up conductor gives no item at all: the end pass ends a flow of the second kind. A lost
conductor (a `running` or `waiting` record, no live process: `conductrec.restart_due`) gives one
`continue` item for the flow itself: `AP flow conduct --flow <flow>`. The watchdog starts it too, and a second start is harmless (the process
lock). Only the items of the chat stay. A flow with work and no conductor (no conductor record:
autopilot 2.1.0 started it, 2.2.1 started it with `driver_steps = off`, or a CLI older than 1.3.0
rebuilt it) gets no item either: `NO_CONDUCTOR` tells the chat to ask the user.

While the epic gate runs (`epicstage`), the text of that item and the reason of a live conductor
name the stage: `final checks of the epic: <the last news line>`. The item is the same: no chat
worker runs the gate.

A session that the user stopped is `blocked`: only the user brings it back.

A flow that is due (`flowreopen.due`: a reopening that a kill stopped, or a queued story of an ended
flow), also a `done` one, gets one `continue` item for the flow itself: `AP flow conduct --flow
<flow>`. No story and no other part gets an item then; the items of the chat stay.

A part that a live conductor runs gets no item, with one exception: a lost session that the watchdog
does not restart, because only the owner can do the step (`Part.needs_owner`).
"""
import collections
import re
import shlex
from pathlib import Path

from . import (
    common, conductlaunch, conductrec, decidelaunch, epicstage, flowdone, flowreopen, guard,
    journal, prhost, recoverchat, simplestory, switchreport)
from .common import one_line, read_json
from .flowcmd import answered_kind
from .flows import (
    DONE, flow_questions, flow_sessions, PENDING, require_flow, step_id, story_label)
from .flowwatch import worker_quiet
from .publish import RESULT_RE
from .sessionlaunch import REGISTER_WAIT_S
from .sessions import ENDED, session_lost
from .uncommitted import resume_lost, RESUME_LOST
from .watch import lease_live

# the journaled operations, the first to finish first; the stage of each (None: of its session)
OPS = {'answer': None, 'resume': None, 'account-switch': None, 'design-start': 'plan',
       'design-worktree': 'plan', 'run-step': 'run', 'new-worktree': 'run', 'publish': 'publish',
       'merge': 'merge', 'wake': None, prhost.FINAL_KIND: None}
CHAT_OPS = ('account-switch', 'wake')  # the chat finishes them (switch_item, wake_item)
STORY_OPS = ('design-worktree', 'run-step', 'publish', 'merge')  # the key is the story id
JOURNAL_RE = re.compile(f"({'|'.join(OPS)})(?:-(.+))?")  # <kind>[-<key>], a journal file name
DESIGN_LABELS = {'design': 'design session', 'design-review': 'design review session'}
NO_CONDUCTOR = ('no conductor runs it and it has work left: for a rebuilt flow, run AP flow '
                'rebuild again; if no conductor starts, tell the user, who runs and publishes each '
                'story that is not done by hand')

# what a part does next
Step = collections.namedtuple('Step', 'stage why command folder', defaults=(None, None))


def created(s):
    return s['meta'].get('created') or 0


def quote(text):
    return shlex.quote(str(text))


def last(items):
    return items[-1] if items else None


def session_label(meta):
    """The name of a session in an item text: from its mode, so a lost design session says so.
    The command of the item stays `AP resume <id>`: the resume carries the old argv."""
    return DESIGN_LABELS.get((meta or {}).get('mode'), 'session')


def step_ended(step):
    """True for a story with no work left: merged, failed, or blocked with no merge conflicts."""
    state = step.get('state') or 'queued'
    return state in ('done', 'failed') or state == 'blocked' and not step.get('conflicts')


class Flow:
    """What the state folder holds about one flow."""

    def __init__(self, flow):
        self.flow, self.info = flow, require_flow(flow)
        self.steps = self.info.get('steps') or {}
        self.due = flowreopen.due(flow, self.info)  # the conductor opens it again first
        self.conducted = conducted(flow, self.info)  # why no item starts a part, or None
        self.lost = lost_conductor(flow, self.info)  # the record of a conductor to start again
        self.no_conductor = None if self.conducted or not simplestory.has_work(
            self.info, flowdone.flow_finished(self.info)) else NO_CONDUCTOR
        self.switch = switchreport.FlowSwitch(flow, self.info)
        self.questions = flow_questions(flow)
        self.sessions, self.decisions = [], []  # the decision models are no part of the work
        for entry in flow_sessions(flow):
            folder = common.state_root() / 'sessions' / entry['session']
            s = dict(entry, step=step_id(entry['step']), dir=folder,
                     meta=read_json(folder / 'session.json', {}) or {},
                     st=read_json(folder / 'state.json', {}) or {})
            if s['status'] == 'starting' and not s['st'].get('pid'):  # it registers soon
                s['alive'] = common.now() - created(s) < REGISTER_WAIT_S
            if not decidelaunch.is_report(s['meta']):  # nobody resumes a report model
                (self.decisions if decidelaunch.is_decide(s['meta']) else self.sessions).append(s)
        self.sessions.sort(key=lambda s: (created(s), s['session']))
        self.metas = {s['session']: s['meta'] for s in self.sessions}
        self.ops = [self.op(op) for op in journal.open_ops(common.flow_dir(flow) / 'ops')]
        # a readable journal of the final request has no step: the next publish uses it
        self.ops = [op for op in self.ops
                    if op['kind'] != prhost.FINAL_KIND or op.get('error')]
        for s in self.sessions:
            self.ops += [self.op(op, s) for op in journal.open_ops(s['dir'] / 'ops')]

    @staticmethod
    def op(record, s=None):
        """An open journal (of session s) with its kind, key, story and whether a live command
        works on it now. The file name counts: it is also there when the file is unreadable."""
        path = Path(record['path'])
        m = JOURNAL_RE.fullmatch(path.stem)
        kind, key = (m[1], m[2]) if m else (None, None)
        owner = common.lock_owner(path.with_suffix('.lock'))
        return {**record, 'kind': kind, 'key': key, 'of': s,
                'step': s['step'] if s else key if kind in STORY_OPS else None,
                'running': bool(owner) and not common.owner_gone(owner[1], owner[3])}

    def story_of(self, q):
        """The story of a question: the story of its session, else none."""
        for s in self.sessions:
            if s['session'] == q.get('session'):
                return s['step']
        return None


class Part:
    """One story of the flow, or the flow itself (sid None)."""

    def __init__(self, data, sid=None):
        self.data, self.flow, self.info, self.sid = data, data.flow, data.info, sid
        self.step = data.steps.get(sid) or {}
        # a session that ended before the story was queued again belongs to an older try
        self.again = max((h.get('t') or 0 for h in self.step.get('history') or ()
                          if h.get('to') == 'queued'), default=0)
        self.sessions = [s for s in data.sessions if s['step'] == sid
                         and (s['alive'] or created(s) >= self.again)]
        # the newest one carries on every older one (a resume makes a new session)
        self.session = last(self.sessions)
        self.questions = [q for q in data.questions if data.story_of(q) == sid]
        # of an operation that the chat finishes, only a damaged journal counts here
        self.ops = [op for op in data.ops if op['step'] == sid and op['kind'] != 'answer'
                    and (op['kind'] not in CHAT_OPS or op.get('error'))]

    kind = property(lambda self: self.info.get('kind'))
    state = property(lambda self: self.step.get('state') or 'queued')  # of a story

    # --- the choice of the action

    def recover(self):
        """The item of this part. None: its work goes on. A text: it has no work now, and why
        (empty: nothing to say)."""
        if self.data.due:  # before the parts: the reopening comes first
            if self.sid is not None:
                return ''
            return self.item(
                'continue', self.info.get('stage'),
                'a story is queued again, or a kill stopped the reopening of the flow: run the '
                'command in the background to open the flow and start its conductor',
                f'AP flow conduct --flow {self.flow}')
        if self.data.conducted:
            if self.sid is not None:
                return '' if self.data.lost else self.needs_owner() or ''
            if self.data.lost:
                return self.item(
                    'continue', self.info.get('stage'),
                    f"its conductor process is lost (record {self.data.lost.get('state')}, no "
                    'live process): run the command in the background to start it again'
                    + at_stage(self.flow, self.info),
                    f'AP flow conduct --flow {self.flow}')
            return self.needs_owner() or self.data.conducted
        if any(op['running'] for op in self.ops):
            return None
        ops = [op for op in self.ops if not self.outdated(op)]
        switch = self.data.switch
        if any(s['session'] in switch.moves for s in self.sessions) \
                and not any(op.get('error') for op in ops):
            return None  # the item of the chat (switch_item) moves it
        if ops:
            order = list(OPS)
            return self.finish(min(ops, key=lambda op: order.index(op['kind'])
                                   if op['kind'] in order else -1))
        s = self.session
        if s and s['session'] in switch.blocked:
            return self.block(stage_of(s), switch.blocked[s['session']])
        if s and s['alive'] and not switch.why_stopped(s['session']):
            return None if self.watched(s) else self.item(
                'watch', stage_of(s), f"session {s['session']} is live, but nothing watches it",
                f"AP next {s['session']} --catch-up")
        ended = self.ended()
        if ended is not None:
            return ended
        if s and s['status'] != 'done' and not self.published_end(s):
            return self.resume(s)
        if self.kind == PENDING:  # the chat does the triage itself
            todo = self.next_triage_step() if self.sid is None else ''
            return todo if isinstance(todo, str) else self.item('continue', *todo)
        return (self.data.no_conductor or '') if self.sid is None else ''

    def needs_owner(self):
        """The item of a lost session that neither the conductor nor the watchdog continues, or of one that
        the account switch did not move, or None. The conductor follows a lost session and
        waits for its restart, so with no item the work would wait with no end. A session that ended is
        work of the conductor."""
        s, switch = self.session, self.data.switch
        if not s or self.ended() is not None or s['session'] in switch.moves \
                or any(op['running'] for op in self.ops):
            return None
        if s['session'] in switch.blocked:  # it can still run, on the old account
            return self.block(stage_of(s), switch.blocked[s['session']])
        if not session_lost(s['st']):
            return None
        item = self.resume(s)
        if item['action'] == 'blocked' or switch.why_stopped(s['session']):  # it did not start again
            return item
        refused = (guard.read(s['dir']) or {}).get('refused')
        return self.block(stage_of(s), (
            f"{session_label(s['meta'])} {s['session']} is lost, and its restart was refused: {refused}\n"
            f"Remove the cause first. Run AP resume {s['session']} only when the user says that it is "
            'gone.'), resume=f"AP resume {s['session']}") if refused else None

    def outdated(self, op):
        """True when a newer session, which the operation did not start, carries on the work. A
        started run whose story is not marked running yet is never outdated."""
        s = self.session
        if op.get('error') or not s or created(s) <= (op.get('started') or 0):
            return False
        mark = (op.get('done') or {}).get('reserve') or {}
        mine = (op.get('data') or {}).get('session') or (mark.get('data') or {}).get('session')
        return s['session'] != mine and not (op['kind'] == 'run-step' and self.state == 'planning')

    def watched(self, s):
        """True when a watcher holds the live session s (the watch of the chat is watcher.json,
        that of a decision model is worker.json), or did so a moment
        ago."""
        if any(lease_live(read_json(s['dir'] / name, {}) or {})
               for name in ('watcher.json', 'worker.json')):
            return True
        return worker_quiet(self.flow, s['dir'], s['st']) is None

    def ended(self):
        """Why a story has no work left, or None."""
        if self.sid is None or not step_ended(self.step):
            return None
        return '' if self.state == 'done' else f'{self.name()} is {self.state}'

    def published_end(self, s):
        """True for a failed or stopped run of a simple flow that is published already: the
        flow is finished (a run is published whatever its outcome)."""
        return self.kind == 'simple' and s['kind'] == 'run' and s['status'] in ENDED \
            and bool(publish_result(s))

    def resume(self, s):
        """The item of a session that ended before its work was done."""
        blocked = resume_lost(s['meta'], s['kind'])
        if blocked:
            return self.block(stage_of(s), blocked)
        blocked = self.user_first(s)
        if blocked:
            return self.block(stage_of(s), blocked, resume=f"AP resume {s['session']}")
        status = s['status']
        # a lost session whose folder changed: the runner would work on the wrong branch
        record = None if status in ENDED else guard.read(s['dir'])
        problem = record and guard.folder_problem(s['meta'], record)
        if problem:
            return self.block(stage_of(s), f'{RESUME_LOST}{problem}\nBring the branch of the '
                              'session back in its folder, then run AP flow recover again. If '
                              f"the change is wanted, run AP resume {s['session']}.")
        why = {'stopped': 'was stopped',  # and the answer of the user came after that
               'failed': f"failed: {one_line(s['st'].get('last_error'))[:200] or 'no error text'}"
               }.get(status, f'is lost (its supervisor is gone, status {status})')
        switched = status not in ENDED and self.data.switch.why_stopped(s['session'])
        why = switched or f"{session_label(s['meta'])} {s['session']} {why}"
        return self.item('resume', stage_of(s), why, f"AP resume {s['session']}")

    def user_first(self, s):
        """Why a session that ended must not just resume, with the step of the user in the next
        line, or None. A stop is a choice of the user, and the idle wake-up brings the chat here
        with no word of the user. A lost session whose inbox holds a stop request (an `AP stop`
        that a kill cut) is the same: `AP resume` would start a new session with no stop."""
        sid, label = s['session'], session_label(s['meta'])
        if s['status'] == 'stopped':
            return (f'{label} {sid} was stopped\nRun AP resume '
                    f'{sid} only when the user wants this work to go on.')
        if s['status'] not in ENDED and guard.stop_request(s['dir']):
            return (f'{label} {sid} is lost and its inbox holds a stop request\nAsk the user. '
                    f'Run AP resume {sid} only when the user wants this work to go on.')
        return None

    def block(self, stage, text, **more):
        """The item that waits for the user: the reason, then the step in the lines below it. With
        `resume`, a yes of the user is the whole step: `recoverask` then gives this command."""
        why, _, step = text.partition('\n')
        return self.item('blocked', stage, why, user_step=step, **more)

    def finish(self, op):
        """The item of an operation that a kill stopped."""
        kind = op['kind']
        stage = OPS.get(kind) or (stage_of(op['of']) if op['of'] else self.info.get('stage'))
        if op.get('error') or kind is None:
            return self.block(stage, f"the journal {op['path']} cannot be read\nShow this file to "
                                     'the user. Do not remove or edit it without asking.')
        params = op.get('params') or {}
        run = op['of'] or last([s for s in self.sessions if s['kind'] == 'run']) or {}
        run, folder = run.get('session') or self.step.get('session'), None
        if kind == 'resume':
            command = f"AP resume {params.get('session')}"
        elif kind == 'publish' and op['of']:  # a single run
            mode = '' if params.get('mode') == 'pr' else f" --mode {params.get('mode')}"
            command = f"AP publish {run}{mode} --base {quote(params.get('base'))}"
        elif kind == 'publish':
            command = f'AP publish {run} --step {self.sid}'
        elif kind == 'run-step':
            command, folder = self.run_command(params.get('plan')), self.step.get('worktree')
        elif kind == 'new-worktree':
            path = params.get('path')
            folder = params.get('repo')
            command = (f"{self.run_command(params.get('plan'))} --new-worktree --branch "
                       f"{quote(params.get('branch'))}" + (
                           f' --worktree-path {quote(path)}' if path else ''))
        elif kind == 'design-start':
            command, folder = self.start_command(params.get('design')), self.info.get('repo')
        else:
            command = f"AP design {kind.replace('design-', '')} {self.sid} --flow {self.flow}"
        done = ', '.join(op.get('done') or {}) or 'no step'
        return self.item('finish-op', stage, f'a kill stopped {kind} (done: {done})', command,
                         folder)

    # --- the next stage

    def run_command(self, plan):
        step = f' --step {self.sid}' if self.sid is not None else ''
        return f'AP run --plan {quote(plan)} --flow {self.flow}{step}'

    def start_command(self, design):
        return f'AP design start {quote(design)} --flow {self.flow}'

    def next_triage_step(self):
        """The Step of a `pending` flow, or a text why there is none."""
        q = last([q for q in self.questions if q.get('decision') == 'triage'])
        if q and q['state'] == 'open':
            return f"it waits for the answer of {q['qid']}: AP flow next shows it"
        if q and q['state'] == 'answered':
            answer = q['answer']['summary']
            kind = answered_kind(answer)
            return Step('triage', f"{q['qid']} is answered: {answer}", f'AP flow kind --flow '
                        f'{self.flow} --kind {kind} --reason {quote(answer)}')
        return 'ask the triage question: one story (simple) or an epic (complex)'

    # --- the item

    def name(self):
        return story_label(self.info, self.sid)

    def item(self, action, stage, why, command=None, folder=None, **more):
        """One action of this part: the chat runs its command."""
        return {'action': action, 'step': self.sid, 'story': self.name(), 'stage': stage,
                'why': why, 'command': command, 'folder': folder,
                'session': self.session['session'] if self.session else None, **more}


def conducted(flow, info):
    """Why no item starts for a part of the flow: its conductor runs it. None when no conductor
    owns the flow."""
    if not conductrec.owns(flow, flowdone.flow_finished(info), info):
        return None
    rec = conductrec.read(flow) or {}
    if rec.get('refused'):
        log = common.flow_dir(flow) / conductlaunch.FOLDER / conductlaunch.LOG
        return (f"its conductor stopped ({rec['refused']}): the driver ends the flow now. To continue "
                f'it before its end, read {log}, then run AP flow conduct --flow {flow}')
    return ('its conductor runs it (AP flow conduct, claim driver): the watchdog starts a lost '
            'conductor again' + at_stage(flow, info))


def at_stage(flow, info):
    """` · final checks of the epic: <news line>` while the epic gate runs, else ''."""
    where = epicstage.place(flow, info)
    return f' · {where}' if where else ''


def lost_conductor(flow, info):
    """The record of the conductor when it must start again (the rule of the watchdog), else
    None."""
    if conductrec.restart_due(flow, flowdone.flow_finished(info), info):
        return conductrec.read(flow)
    return None


def stage_of(s):
    """The stage of a session."""
    return 'run' if s['kind'] == 'run' else 'plan'


def publish_result(s):
    """The last result that publish logged for the run session s, or None."""
    return last([d['text'] for d in common.read_jsonl(s['dir'] / 'decisions.jsonl')
                 if d.get('by') == 'autopilot' and RESULT_RE.match(d.get('text') or '')])


def plan(flow):
    """What continues the flow: {items, why}; it reads the state and changes nothing.

    why says why there is no item.
    """
    data = Flow(flow)
    info, state = data.info, data.info.get('state') or 'active'
    out = {'flow': flow, 'kind': info.get('kind'), 'stage': info.get('stage'), 'state': state,
           'items': [], 'why': None}
    if state in ('stopped', 'paused', DONE) and not data.due:
        return dict(out, why=f'it is {state}')
    parts = [Part(data)] + [Part(data, sid) for sid in data.steps]
    found = [(part, part.recover()) for part in parts]
    items = recoverchat.items(data, Part(data)) + [x for _, x in found if isinstance(x, dict)]
    if state in ('stopping', 'pausing'):  # it starts nothing, but an ending runner can still ask
        items = [i for i in items if i['action'] == 'watch']
        return dict(out, items=items, why=None if items else f'it is {state}')
    out['items'] = items
    if not items:
        out['why'] = '; '.join(text for _, text in found if isinstance(text, str) and text) or \
            'no session or operation is lost'
    return out

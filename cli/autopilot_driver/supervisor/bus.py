"""The team chat of the agents of a run and of a decision model: their environment, and the service
of their outbox.

    runner_env ─┐
    decide_env ─┴► add_chat: outbox, shim, AUTOPILOT_BUS_DIR ─► the agents
    the bus thread ───────► each request ─► busagent ─► its answer                    each POLL_S
                       ├──► hook-claude, hook-codex ─► state['hook_marks']            each POLL_S
                       └──► who.txt, read.txt and new, when they changed              each REFRESH_S
    remove_runner_folder ─► the thread ends ─► one last pass ─► the temporary folder goes

Note: one thread does all work of the bus. So a slow bus never delays the run, and a problem of the bus
is one line of supervisor.log. That line names the kind of the error and the code line only: the text of
an error can hold a text of an agent, and so a secret.

- The supervisor sets the author. No text of a message starts an action of the driver.
- A `say` that the bus cannot take now stays in the outbox, and a later pass tries it again. A busy
  lock ends the posts of one pass. Each other request gets the answer that the chat is not available.
- The read mark moves only after an agent took the answer of its `read`: then the answer file is gone.
- `new` is for a hook, which takes the file away. A file that is gone was shown. So the thread removes
  the file before it writes another one, and before the answer of a `read`, which shows the same
  messages. What the hook showed is known to this supervisor only: a new one starts a new agent.
- The hook of the plugin leaves a mark for its host in the outbox. The thread saves this host in
  `hook_marks` of `state.json`, for `doctor`. Only the name counts: the agent can write the outbox, so
  the thread never reads a mark.
- The thread waits while a record of the flow or of the session is lost: a read of the flow would start
  the restore, and the check of survive.py would not see the loss.
"""
import contextlib
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

from .. import busagent, busshim, busstore, busview, common, hostenv, outbox
from ..sessions import write_shims

POLL_S = 0.2  # between two looks at the requests
REFRESH_S = 5  # between two looks at the log, and before a new try of a post that failed
END_S = 10  # the longest wait for the thread at the end of the run
HOOK_HOSTS = 'claude', 'codex'  # the hook leaves the mark `hook-<host>` (plugin/scripts/bus_hook.py)


class Bus:
    """What the bus thread of one run knows. box: the outbox.Outbox of the run."""

    def __init__(self, box):
        self.box, self.ended, self.thread = box, threading.Event(), None
        self.agent = self.tail = None  # the first pass makes them: they read files and can ask Git
        self.given = {}  # {id of an answered `read`: (the next read mark, the time of the answer)}
        self.later = {}  # {request id of a post that failed: the time of the next try}
        self.refresh_at = 0
        self.texts = {}  # {file of the digest: its text}
        self.last = []  # the last messages that the agent can see
        self.urgent = []  # the messages for the hook, also the shown ones
        self.new, self.shown = [], set()  # message ids: in the file `new`, and the ones that a hook took


class BusMixin:
    """The outbox of a runner or of a decision model: who serves it, and what its agents get."""

    def add_chat(self, env, shims=None):
        """Add the team chat to env: a temp folder with the outbox and the shim in `bin`, first in
        PATH. env always gets `AUTOPILOT_AGENT=1`, and `AUTOPILOT_BUS_DIR` only with an outbox.
        shims(bindir, box) writes the shim files; with none, the folder gets the bus shim only.
        OSError for a folder that cannot be made or written: env then has no chat."""
        env.pop(hostenv.BUS_ENV, None)
        env[hostenv.AGENT_ENV] = '1'
        if self.run_tmp is None:
            self.run_tmp = Path(tempfile.mkdtemp(prefix='autopilot-run-'))
        box = self.open_bus()
        bindir = self.run_tmp / 'bin'
        if shims:
            shims(bindir, box)
        elif box:
            busshim.write(common.make_dirs(bindir), box)
        else:
            return
        env['PATH'] = str(bindir) + os.pathsep + env.get('PATH', '')
        if box:
            env[hostenv.BUS_ENV] = box

    def runner_env(self):
        """The environment of the runner: no host session variable, and no path of the real
        state folder or session, so no command of a task can reach them by a variable.

        AUTOPILOT_STATE_DIR names a throwaway folder (unset would give the live default). The
        shims are beside it and are written again for each attempt.
        """
        env = hostenv.clean_env()
        self.add_chat(env, lambda bindir, box: write_shims(self.sdir, bindir, box))
        env['AUTOPILOT_STATE_DIR'] = str(common.make_dirs(self.run_tmp / 'state'))
        # a driver command of a task never reads or writes the mirror of a real repository
        env['AUTOPILOT_MIRROR_FENCE'] = str(self.run_tmp)
        env.pop('AUTOPILOT_SESSION', None)
        return env

    def remove_runner_folder(self):
        """Remove the temp folder that add_chat made: the last step of the supervisor."""
        if self.run_tmp is not None:
            self.close_bus()
            shutil.rmtree(self.run_tmp, ignore_errors=True)
            self.run_tmp = None

    # the start and the end

    def open_bus(self):
        """The path of the outbox of this run, or None: the run goes on without it. The first call
        makes the outbox and starts its thread. A session with no flow has no address."""
        if self.bus is None and common.FLOW_ID_RE.fullmatch(self.meta.get('flow') or ''):
            box = None
            try:
                box = outbox.Outbox(self.run_tmp / outbox.FOLDER, self.bus_note)
                bus = Bus(box)
                bus.thread = threading.Thread(target=self.serve_bus, args=(bus,), daemon=True)
                bus.thread.start()
                self.bus = bus
                self.state.setdefault('hook_marks', [])  # a list that is there stays
            except (OSError, RuntimeError) as exc:  # RuntimeError: the system gives no new thread
                self.bus_fault(exc)
                if box:
                    box.close()
        return self.bus and self.bus.box.path

    def serve_bus(self, bus):
        """The bus thread."""
        while not bus.ended.wait(POLL_S):
            self.bus_pass(bus)

    def close_bus(self):
        """End the thread, then look at the outbox a last time."""
        bus, self.bus = self.bus, None
        if bus is None:
            return
        bus.ended.set()
        bus.thread.join(END_S)
        if bus.thread.is_alive():
            return  # a slow disk holds it, and it still uses the outbox. It ends with this process
        self.bus_pass(bus)
        bus.box.close()

    # the lines of the log

    def bus_note(self, line):
        """One line in supervisor.log."""
        with contextlib.suppress(OSError, ValueError):  # a closed or full log never ends the thread
            print(f'team chat: {line}', file=sys.stderr, flush=True)

    def bus_fault(self, exc):
        """The line of a problem of the bus: one time for each problem of this supervisor."""
        *_, last = traceback.extract_tb(exc.__traceback__)
        why = f' ({exc.strerror})' if getattr(exc, 'strerror', None) else ''
        line = f'{type(exc).__name__}{why} at {Path(last.filename).name}:{last.lineno}: the run goes ' \
               'on without it'
        if line not in self.bus_faults:
            self.bus_faults.add(line)
            self.bus_note(line)

    # one pass

    def bus_pass(self, bus):
        """One look at the outbox. It never raises. The last one, after the end of the thread, tries
        each post again and writes no digest."""
        if self.flow_file and not self.flow_lost and not self.flow_file.is_file() \
                or not (self.sdir / 'session.json').is_file():
            return
        try:
            self.save_hook_marks(bus)  # first: a fault of the chat log must not hide a mark
            if bus.agent is None:
                bus.tail = busstore.Tail()
                bus.agent = busagent.Agent.of_session(self.meta)
            self.save_read_marks(bus)
            self.answer_requests(bus)
            if not bus.ended.is_set() and time.monotonic() >= bus.refresh_at:
                bus.refresh_at = time.monotonic() + REFRESH_S
                self.refresh_bus(bus)
        except (Exception, SystemExit) as exc:  # SystemExit: `common.die`
            self.bus_fault(exc)

    def save_hook_marks(self, bus):
        """Save each host whose hook left its mark in the outbox."""
        marks = self.state.get('hook_marks') or []
        found = [host for host in HOOK_HOSTS
                 if host not in marks and bus.box.has(f'hook-{host}')]
        if found:
            self.state['hook_marks'] = marks + found  # a new list: `save` of another thread reads it
            self.save()

    def save_read_marks(self, bus):
        """Move the read mark for each answer that an agent took. An answer that stays moves none. A
        mark that cannot be saved is lost: it shows old messages again, and it stops no request."""
        for rid, (mark, _) in list(bus.given.items()):
            if not bus.box.has_answer(rid):
                del bus.given[rid]
                try:
                    bus.agent.save(mark)
                except OSError as exc:
                    self.bus_fault(exc)

    def answer_requests(self, bus):
        """Answer each request of the outbox, the oldest first. The last pass runs on the main thread,
        so after END_S it leaves the rest: a slow Git or disk must not hold the end of the run."""
        busy, end = False, time.monotonic() + END_S
        for rid, request in bus.box.requests():
            if bus.ended.is_set() and time.monotonic() > end:
                self.bus_note('outbox: the last pass took too long: the other requests get no answer')
                break
            self.save_read_marks(bus)
            post, mark = request['command'] == outbox.SAY, None
            waits = time.monotonic() < bus.later.get(rid, 0) and not bus.ended.is_set()
            if post and (busy or waits):
                continue
            try:
                text, mark = self.bus_answer(bus, request)
            except (Exception, SystemExit) as exc:
                self.bus_fault(exc)
                if post and isinstance(exc, OSError):
                    busy = busy or isinstance(exc, common.LockTimeout)
                    bus.later[rid] = time.monotonic() + REFRESH_S
                    continue
                text = busshim.NO_CHAT
            bus.later.pop(rid, None)
            bus.box.answer(rid, text)
            if mark:
                bus.given[rid] = mark, time.monotonic()

    def bus_answer(self, bus, request):
        """(the answer to the request, the next read mark or None)."""
        command, text, agent = request['command'], request['text'], bus.agent
        if command == outbox.READ:
            answer = agent.read()
            self.take_back_new(bus)
            return answer
        if command == outbox.WHO:
            return agent.who(), None
        if command == outbox.SEARCH:
            return agent.search(text, request['all']), None
        # a copy: the main loop adds the secrets of the next attempt
        return agent.say(text, request['to'], tuple(self.secrets)), None

    # what an agent gets that sends no command

    def refresh_bus(self, bus):
        """Read the new messages. Write the digest and the file `new` again when they changed."""
        seen = [message for message in bus.tail.read() if bus.agent.sees(message)]
        bus.last = [*bus.last, *seen][-busview.SHOWN:]
        bus.urgent += filter(bus.agent.is_urgent, seen)
        for name, text in ((outbox.WHO_TEXT, bus.agent.who()),
                           (outbox.READ_TEXT, bus.agent.digest(bus.last))):
            if bus.texts.get(name) != text:
                bus.box.write(name, text)
                bus.texts[name] = text
        self.write_new(bus)

    def write_new(self, bus):
        """Write the file `new`: the direct and owner messages that no `read` and no hook showed."""
        if any(time.monotonic() - t < busshim.WAIT_S for _, t in bus.given.values()):
            return  # an agent takes the answer of a `read` now, and the answer can show them
        if bus.new and not bus.box.has(outbox.NEW):
            self.take_back_new(bus)
        wanted = [message for message in bus.agent.unread(bus.urgent, self.state['started'])
                  if message['id'] not in bus.shown]
        text, shown = bus.agent.hook(wanted)
        ids = [message['id'] for message in shown]
        if ids == bus.new or not self.take_back_new(bus):
            return  # nothing changed, or a hook took the file at this moment: the next look sees it
        if ids:
            bus.box.write(outbox.NEW, text)
            bus.new = ids

    def take_back_new(self, bus):
        """Remove the file `new`. False when a hook took it before: then it showed the messages."""
        there = not bus.new or bus.box.remove(outbox.NEW)
        if not there:
            bus.shown.update(bus.new)
        bus.new = []
        return there

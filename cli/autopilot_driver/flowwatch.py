"""The flow watcher: `flow next` gives the orchestrator chat what needs it in one flow; `flow
list` finds the flows of a repository.

It holds the flow watcher lease (flows/<flow>/watcher.json) and blocks until the head of the
question queue is new (or is replayed to a new chat, or was reported but never shown), the
reminder time of the head comes, a session of the flow has notable news, a story changes its
state, a session is lost, the conductor (the claim `driver`) renews no lease for the watch gap, a
worker logs an implement decision that `decide = 0` made, a change request of the user
is recorded, applied or refused (changes.update_lines), the epic gate writes a news line
(`epicstage`: one `◆` update line for each), the account of the chat changes, a limit
with a known reset has no wake-up of the chat, the wake-up of the flow reaches its time, the flow
is done (then it ends at once, with `FLOW done`), or the timeout ends.

A side task (`side`): the end of one (its result waits) ends the wait once; its start is in the
next report and ends no wait. Both lines hold the id and fixed text only. The cursor key `side`
maps an id to the state reported; a new chat reports each `running` and `ended` task again.

A routine update (grouped) ends no wait by itself: it waits for one of the findings above, or for
grouped.HOLD_S. The flow cursor keeps when that wait began (`held`).

The wake-up (wakeplan): only a call that started after the wake time takes it. A call of a chat
that was limited can be older than that time, so it reports the wake-up and takes nothing.

The account of the chat: the start of the call records it; the wait records only a new login in
the same folders. Each poll runs the stored switch (acctswitch), also one that a hook recorded.

The cursors move only after the report is printed.

A terminal watcher (`termlease`) calls `flow_next` again and again with its own owner id. Only its
first call takes the lease. It changes no owner, target or account of the flow, and a set `stop`
ends its call with no write.

The flow cursor (flows/<flow>/seen.json) keeps what was reported: the head, the story states,
the closed questions, the problems, the counts of the `decide = 0` lines, the switch lines, the
lines of the epic gate (`epic_stages`) and of the change requests (`changes`) and the limit
resets whose wake-up command it gave (`limits`).
The update lines of each session continue after the chat's cursor of that session (its seen.json),
are tagged with the story and kind, and go to flows/<flow>/to-post.json for the Stop hook. So do the
other progress lines that the report holds in its update block (`flowtext.progress_lines`): the head
line of an account switch, the story changes and the closed questions.
"""
import contextlib
import os
import sys
import threading
import time

from . import (
    acctswitch, changes, chataccount, common, conductrec, epicstage, grouped, qshow, side,
    switchreport, termlease, waiting, wakeplan, watchdogjob)
from .common import die, emit, now, read_json, session_active, write_json
from .timing import NOT_ASKED
from .events import event_line
from .watch import (
    WAIT_QUIET, before_unsaved_prompt, events_since, lease_live, note_to_post, superseded)
from .wake import host_session_id, own_agent, own_tab, targets_of
from pathlib import Path

from .flows import (
    DONE, FlowError, QUIET_STATES, edit_flow, flow_sessions, lapsed_workers, lease_file, load_flow,
    queue_summary, require_flow, run_flow_command, session_entry, unanswered,
    watcher_state)
from .flowcmd import settle_stop
from .flowdone import WORK_LEFT
from .flowtext import flow_text, progress_lines, skipped_line, tag
from .questions import poll as poll_queue, unmark_reminder

POLL_S = float(os.environ.get('AUTOPILOT_FLOW_POLL_S', 1))
CURSOR = 'seen.json'  # the flow cursor, in the flow folder
TAKEN = 'taken'  # what a poll of a watcher gets when another watcher has the lease
LIVE = ('running', 'waiting', 'restarting', 'starting')
# what a done flow still reports: its last news, but no question and no problem to solve
DONE_NEWS = ('flow_state', 'not_asked', 'switches', 'restored', 'changes', 'epic_stages', 'closed',
             'steps', 'news')


def flow_session_dirs(flow, cache):
    """The session folders of the flow, oldest first; the listing is read again only when the
    sessions folder changes (a new session)."""
    common.on_sessions(flow)
    root = common.state_root() / 'sessions'
    try:
        stamp = root.stat().st_mtime_ns
    except OSError:
        return []
    if cache.get('stamp') != stamp:
        found, complete = [], True
        for d in sorted(root.iterdir()):
            meta = read_json(d / 'session.json', {}) or {}
            if meta.get('flow') == flow:
                found.append((d, meta))
            elif not meta and d.is_dir():  # a new session writes session.json after its folder
                complete = False
        # a folder without session.json may still get one: read the listing again next time
        cache.update(stamp=stamp if complete else None, dirs=found)
    return cache['dirs']


def worker_quiet(flow, d, st):
    """Seconds no worker watched the live session d (worker.json and the worker's lease), or
    None while a worker watches it or did so within the watch gap."""
    if not session_active(st):
        return None
    lease = read_json(d / 'worker.json', {}) or {}
    if lease_live(lease):
        return None
    last = lease.get('ended') or lease.get('started') or 0
    if lease.get('worker'):  # the worker is busy elsewhere (a question wait): its lease counts
        last = max(last, (read_json(lease_file(flow, lease['worker']), {}) or {}).get('t') or 0)
    last = last or st.get('started') or 0
    quiet = now() - last if last else None
    return quiet if quiet is not None and quiet > common.WATCH_GAP_S else None


def lost_conductor(flow, info):
    """The claim of the conductor (the label `driver`) when it renewed no lease for the watch gap:
    a dead conductor, which the watchdog starts again (`conductwatch`). It gives the one `QUIET
    WORKER driver` line; no other claim gives a line."""
    return [w for w in lapsed_workers(flow, info) if w['worker'] == conductrec.LABEL]


def not_asked(folder):
    """The flow decisions that nobody was asked, in the order of the flow log: the implement
    decisions that workers logged because of `decide = 0`, and the trivial prompts of a design
    session (Story 4) or of a story plan session (Story 11) that a decision model answered for
    the conductor (`trivial: true`).

    A queue answer has a qid and comes as a closed question, so it is not one of them.
    """
    return [d for d in common.read_jsonl(folder / 'decisions.jsonl') if not d.get('qid') and (
        (d.get('by') == 'auto' and d.get('reason') == NOT_ASKED) or d.get('trivial') is True)]


def restores(folder):
    """The restores from the state mirror (mirror.py) in the flow log."""
    return [d for d in common.read_jsonl(folder / 'decisions.jsonl') if d.get('restored')]


def new_chat(old, cursor, owner):
    """True when this watch starts the lease of a new chat (a replacement chat).

    With chat ids it compares the chat with the chat the cursor reported to. A host without
    them counts a lease that ended more than the watch gap ago (or none) as a new chat. After a
    terminal each chat is new: it did not see what the terminal showed.
    """
    if cursor.get('chat') and (owner or termlease.is_terminal(cursor['chat'])):
        return owner != cursor['chat']
    if lease_live(old):
        return False
    return not old.get('ended') or now() - old['ended'] > common.WATCH_GAP_S


class FlowWatch:
    """One `flow next` call: the checks of each poll and the report they make. me: its lease."""

    def __init__(self, flow, me):
        self.flow, self.me = flow, me
        self.folder = common.flow_dir(flow)
        self.cursor = read_json(self.folder / CURSOR, {}) or {}
        self.cache = {}
        self.first = True  # the first check of this call

    def check(self, replay):
        """What needs the chat now: a dict of findings (empty: nothing yet)."""
        flow, cur, found = self.flow, self.cursor, {}
        settle_stop(flow)  # a stopping flow ends its finished claims, then becomes stopped
        info = load_flow(flow) or {}
        state = info.get('state') or 'active'
        if state != (cur.get('state') or 'active'):
            found['flow_state'] = {'from': cur.get('state') or 'active', 'to': state}
        skipped = not_asked(self.folder)
        if skipped[cur.get('not_asked') or 0:]:
            found['not_asked'] = skipped[cur.get('not_asked') or 0:]
        switch_lines = switchreport.switch_lines(self.folder)
        switches = switchreport.unseen(switch_lines, cur.get('switch_lines') or 0)
        if switches:
            found['switches'] = switches
        restored = restores(self.folder)
        if restored[cur.get('restored') or 0:]:
            found['restored'] = restored[cur.get('restored') or 0:]
        stages = epicstage.entries(flow)
        if stages[cur.get('epic_stages') or 0:]:
            found['epic_stages'] = stages[cur.get('epic_stages') or 0:]
        change_log = changes.lines(flow)
        change_news = changes.update_lines(flow, change_log[cur.get('changes') or 0:])
        if change_news:
            found['changes'] = change_news
        questions, head, due = poll_queue(flow)
        if head:
            new = head['qid'] != cur.get('head')
            # a new switch: the user can be in a new chat, or away from the open question
            replay = replay or any(x['first'] for x in switches)
            # a head that an earlier call reported but the chat never marked shown comes again;
            # a timer that the conductor started (`shown_by: driver`) is no show to the user
            unshown = self.first and not new and (
                not head['shown'] or head.get('shown_by') == 'driver')
            if new or replay or due or unshown:
                found['question'] = dict(
                    head, replay=bool(replay) and not new, reminder=due, not_shown=unshown,
                    text=qshow.plain_form(head, head['default_in_s']))
        self.first = False
        closed = set(cur.get('closed') or [])
        news = [q for q in questions if q['state'] != 'open' and q['qid'] not in closed and (
            q['state'] == 'stale' or (q.get('answer') or {}).get('by') == 'auto')]
        if news:
            found['closed'] = news
        old_steps = cur.get('steps')
        steps = {sid: s.get('state') for sid, s in (info.get('steps') or {}).items()}
        if old_steps is not None and steps != old_steps:
            # a story that appears queued (design start) is no change of state
            changed = [{'step': sid, 'from': old_steps.get(sid), 'to': state,
                        'title': (info['steps'][sid] or {}).get('title'),
                        'reason': (info['steps'][sid] or {}).get('reason')}
                       for sid, state in steps.items() if old_steps.get(sid) != state
                       and not (sid not in old_steps and state == 'queued')]
            if changed:
                found['steps'] = changed
        lost, sessions = [], []
        folders = flow_session_dirs(flow, self.cache)
        for d, meta in folders:
            st = read_json(d / 'state.json', {}) or {}
            seen = (read_json(d / 'seen.json', {}) or {}).get('seq', 0)
            fresh = before_unsaved_prompt(st, events_since(d, st, seen))
            sessions.append((d, meta, st, fresh))
            if st.get('status') in LIVE and st.get('status') != 'starting' \
                    and common.owner_gone(st.get('pid'), st.get('pid_token')):
                if d.name not in (cur.get('lost') or []) \
                        and not acctswitch.explains_loss(flow, d):
                    lost.append({'session': d.name, 'kind': meta.get('kind'),
                                 'step': meta.get('step'), 'status': st.get('status'),
                                 'last_error': st.get('last_error'),
                                 'log': str(d / 'output.log')})
        unseen = [e for _, _, _, fresh in sessions for e in fresh]
        held_long = self.hold_over(grouped.holds(unseen))
        if held_long or any(e['kind'] not in WAIT_QUIET and not grouped.routine(e)
                            for e in unseen):
            found['news'] = True
        if lost:
            found['lost'] = lost
        lapsed = [w for w in lost_conductor(flow, info)
                  if (cur.get('lapsed') or {}).get(w['worker']) != w['since']]
        if lapsed:
            found['lapsed'] = lapsed
        wake, arm, side_ids, starts = wakeplan.read(flow), None, None, []
        if state not in QUIET_STATES:  # a stopped or done flow wakes nobody
            side_ids, ended, starts = side.news(flow, cur.get('side') or {})
            if ended:  # the end of a task ends the wait; its start does not
                found['side'] = ended
            if wakeplan.due(wake, now()) and cur.get('woke') != [wake['at'], wake.get('armed')]:
                found['wake_due'] = wake
            arm = wakeplan.to_arm(wake, [(d, meta, st) for d, meta, st, _ in sessions], now())
            if arm and arm['reset'] not in (cur.get('limits') or []):
                found['wake_to_arm'] = True
        self.last = {'info': info, 'questions': questions, 'head': head, 'steps': steps,
                     'state': state, 'not_asked': len(skipped), 'restored': len(restored),
                     'switch_lines': len(switch_lines), 'changes': len(change_log),
                     'epic_stages': len(stages), 'side_ids': side_ids, 'side_start': starts,
                     'wake_to_arm': arm, 'sessions': sessions}
        if state == DONE:  # it ends each wait at once
            return {'done': True, **{k: v for k, v in found.items() if k in DONE_NEWS}}
        return found

    def hold_over(self, held):
        """True when the routine lines that wait for the chat are HOLD_S old.

        The flow cursor gets the start of that wait at once: a kill does not start it again."""
        if not held:
            self.cursor.pop('held', None)
            return False
        since = self.cursor.get('held')
        if not since:
            since = self.cursor['held'] = now()
            with watch_lock(self.folder):
                if holds_watch(self.folder, self.me):
                    path = self.folder / CURSOR
                    write_json(path, dict(read_json(path, {}) or {}, held=since))
        return now() - since >= grouped.HOLD_S

    def report(self, found):
        """The report of found plus the update lines of every session; commit() moves the cursors.

        With nothing found (the timeout), a session that has routine lines stays as it is."""
        last, cur = self.last, self.cursor
        self.moves, held = [], False
        workers, waiting_sessions = waiting.waiting_map(
            self.flow, [q for q in last['questions'] if unanswered(q)])
        updates = [skipped_line(d) for d in found.get('not_asked') or []]
        updates += [f"♻ {d.get('text')}" for d in found.get('restored') or []]
        updates += found.get('changes') or []
        updates += [epicstage.line(d) for d in found.get('epic_stages') or []]
        for d, meta, st, fresh in last['sessions']:
            if not found and grouped.holds(fresh):
                held = True
                continue
            label = tag(meta, last['info'], waiting_sessions.get(d.name))
            lines = [f'{label} {line}' for line in (event_line(e) for e in fresh) if line]
            updates += lines
            if fresh:
                # past every event shown here, also one that the state does not hold yet
                self.moves.append((d / 'seen.json', {'seq': max(
                    [st.get('seq', 0)] + [e.get('seq', 0) for e in fresh]), 't': now()}))
        # the side tasks of this report: a start (it ends no wait) and an end
        side_now = {sid: 'running' for sid in last['side_start']}
        side_now.update({sid: 'ended' for sid in found.get('side') or []})
        info, steps = last['info'], last['info'].get('steps') or {}
        states = [s.get('state') for s in steps.values()]
        active = {sid: s.get('state') for sid, s in steps.items()
                  if s.get('state') in ('planning', 'running', 'merging', 'blocked', 'failed')}
        questions = last['questions']
        head = last['head']
        wake, arm = found.get('wake_due'), last['wake_to_arm']
        out = {'flow': self.flow, 'kind': info.get('kind'), 'stage': info.get('stage'),
               'state': last['state'], 'flow_state': found.get('flow_state'),
               'task': info.get('task'), 'switches': found.get('switches') or [],
               'epic': (info.get('design') or {}).get('title'),
               'stories': {'done': states.count('done'), 'total': len(states),
                           'active': active} if steps else None,
               'open_questions': sum(unanswered(q) for q in questions),
               'waiting_for_you': [{'worker': w, 'qid': qid} for w, qid in workers.items()],
               'updates': updates, 'question': found.get('question'),
               'closed': [{'qid': q['qid'], 'state': q['state'], 'question': q['question'],
                           'answer': q.get('answer'), 'stale_reason': q.get('stale_reason'),
                           'accept_error': q.get('accept_error')}
                          for q in found.get('closed') or []],
               'steps_changed': found.get('steps') or [], 'lost': found.get('lost') or [],
               'lapsed': found.get('lapsed') or [],
               'side': [{'id': sid, 'state': side_now[sid]} for sid in sorted(
                   side_now, key=lambda sid: int(sid[1:]))],
               'wake_due': wake and {'at_iso': wakeplan.local_iso(wake['at']),
                                     'reset_iso': wakeplan.local_iso(wake['reset'])},
               'wake_to_arm': arm,
               # the story titles, in the shape of flow.json (flowtext.tag reads them)
               'steps': {sid: {'title': s.get('title')} for sid, s in steps.items()}}
        # a wake-up that is not armed stays in each report, but it is news only once
        out['heartbeat'] = not (updates or found.get('wake_to_arm') or found.get('done') or any(
            out[k] for k in ('question', 'closed', 'steps_changed', 'lost', 'lapsed',
                             'flow_state', 'switches', 'wake_due', 'side')))
        # the cursor: what this chat has now; problems that went away may be reported again
        lapsed_now = {w['worker']: w['since'] for w in lost_conductor(self.flow, info)}
        reported_lapsed = dict(cur.get('lapsed') or {}, **{w['worker']: w['since']
                                                          for w in out['lapsed']})
        if last['side_ids'] is not None:  # the ids of the record only
            reported = {**(cur.get('side') or {}), **side_now}
            cur['side'] = {sid: state for sid, state in reported.items() if sid in last['side_ids']}
        cur.update(
            head=head['qid'] if head else None, steps=last['steps'], state=last['state'],
            # every closed id: the records stay, so a dropped id is news again at each call
            closed=sorted(q['qid'] for q in questions if q['state'] != 'open'),
            lost=sorted(set(cur.get('lost') or []) | {x['session'] for x in out['lost']}),
            not_asked=last['not_asked'], restored=last['restored'],
            switch_lines=last['switch_lines'], changes=last['changes'],
            epic_stages=last['epic_stages'],
            lapsed={k: v for k, v in reported_lapsed.items() if lapsed_now.get(k) == v},
            limits=sorted({*(cur.get('limits') or []), *([arm['reset']] if arm else [])})[-20:],
            held=cur.get('held') if held else None, t=now())
        if wake and termlease.is_terminal(self.me['owner']):  # it takes no wake-up: once is enough
            cur['woke'] = [wake['at'], wake.get('armed')]
        self.to_check = progress_lines(out)[1]  # what the Stop hook looks for in the chat
        return out

    def commit(self):
        """Move the cursors past the last report. Call it after the report is printed: a kill
        before that loses no line."""
        for path, seen in self.moves:
            write_json(path, seen)
        write_json(self.folder / CURSOR, self.cursor)
        if not termlease.is_terminal(self.me['owner']):  # the chat never got lines of a terminal
            note_to_post(self.folder, self.to_check)


def watch_lock(folder):
    """Held while a `flow next` takes over the watch, and while it reports: one report each."""
    return common.file_lock(folder / 'watcher.lock')


def holds_watch(folder, me):
    """True while the lease of the flow is `me`: no newer watch has taken it over."""
    return termlease.same_lease(read_json(folder / 'watcher.json', {}) or {}, me)


def end_watch(folder, me):
    """End the lease `me` of a watcher whose call stopped. The lease of a newer watch stays."""
    with watch_lock(folder):
        if holds_watch(folder, me):
            write_json(folder / 'watcher.json', {'pid': None, 'owner': me['owner'], 'ended': now()})


def replaced(folder, me):
    """True when a newer watch holds the lease: another process, or another owner in this one. A
    lease that went with the state folder is written again (`superseded`). It takes watch_lock."""
    path = folder / 'watcher.json'
    return superseded(path, me, folder / 'watcher.lock') \
        or not termlease.same_lease(read_json(path) or me, me)


def take_over(flow, owner, tab, agent):
    """The chat of this call is in charge of the flow now: it is the owner, at its wake targets,
    and its account is recorded. The caller holds watch_lock, so an older call never writes its
    chat over that of a newer one."""
    info = require_flow(flow)
    if (owner and info.get('owner') != owner) or any(
            info.get(key) != value
            for key, value in targets_of(info, owner, tab, agent).items()):
        with edit_flow(flow) as fresh:
            fresh.update(targets_of(fresh, owner, tab, agent))  # reads the old owner
            fresh['owner'] = owner or fresh.get('owner')
    # outside the block above: a flow whose owner is already right still gets its record
    chataccount.record_chat(flow, owner)


def flow_next(flow, timeout, show=None, owner=None, keep=False, stop=None):
    """Block until something in the flow needs the chat; the report, or None when superseded.

    show(report) prints it; the cursors move after it returns.
    owner: the lease owner of a terminal watcher (`termlease.owner_id`). The call then changes only
    the lease: the owner, the targets and the account of the flow stay those of its chat.
    keep: a later call of the same watcher. It takes no lease that another watcher took since: it
    returns TAKEN and writes nothing.
    stop: a threading.Event that another thread sets to end the call. The call then returns None,
    and writes no lease, no report and no cursor."""
    require_flow(flow)
    folder, stop = common.flow_dir(flow), stop or threading.Event()
    owner, tab, agent = (owner, None, None) if owner else (
        host_session_id(), own_tab(), own_agent())
    terminal = termlease.is_terminal(owner)
    login = switchreport.LoginFile()  # before the account is read: a later login changes the file
    me = {'pid': os.getpid(), 'proc': common.own_token(), 'owner': owner, 'started': now()}
    with watch_lock(folder):
        if stop.is_set():
            return None
        old = read_json(folder / 'watcher.json', {}) or {}
        if keep and termlease.lost(old, me):
            return TAKEN
        watch = FlowWatch(flow, me)  # reads the cursor after the report of the older call
        # a terminal that attaches shows everything again: its screen is empty
        replay = new_chat(old, watch.cursor, owner) or (terminal and not keep)
        write_json(folder / 'watcher.json', me)  # a newer flow next replaces this one
        if not terminal:
            take_over(flow, owner, tab, agent)  # still under the lock
    if (load_flow(flow) or {}).get('state') not in QUIET_STATES:
        watchdogjob.session_start(folder)  # it wakes the chat when nobody watches any more
    if replay:  # a new chat hears about every open problem again
        watch.cursor.update(chat=owner, lost=[], lapsed={}, side={}, limits=[], woke=None,
                            switch_lines=switchreport.for_new_chat(
                                load_flow(flow) or {}, switchreport.switch_lines(folder),
                                watch.cursor.get('switch_lines') or 0))
    end = now() + timeout
    while True:
        if stop.is_set():
            return None
        acctswitch.switch(flow)  # with the stored account: an old process does no harm
        found = watch.check(replay)
        if found or now() >= end:
            break
        if replaced(folder, me):
            return None
        time.sleep(POLL_S)
        if login.changed() and not terminal:
            with watch_lock(folder):
                if holds_watch(folder, me):
                    chataccount.record_chat(flow, owner, login_only=True)
    with watch_lock(folder):
        if stop.is_set() or not termlease.same_lease(read_json(folder / 'watcher.json') or me, me):
            if (found.get('question') or {}).get('reminder'):
                unmark_reminder(flow, found['question']['qid'])
            return None
        # the chat starts the next watch in a moment: the hooks must not call that gap unwatched
        write_json(folder / 'watcher.json', {'pid': None, 'owner': owner, 'ended': now()})
        out = watch.report(found)
        if show:
            show(out)
        watch.commit()
        if found.get('wake_due') and not terminal:  # only a chat can do the work of a wake-up
            # after the report, so a kill leaves it to the watchdog; a held lock to the next call
            with contextlib.suppress(common.LockTimeout):
                wakeplan.take(flow, me['started'])
        return out


def sessions_by_flow(limit=200):
    """{flow: its sessions, oldest first} over the newest limit sessions: one scan for many flows."""
    root = common.state_root() / 'sessions'
    out = {}
    for d in sorted(root.iterdir(), reverse=True)[:limit] if root.exists() else []:
        meta = read_json(d / 'session.json', {}) or {}
        if meta.get('flow'):
            out.setdefault(meta['flow'], []).insert(0, session_entry(d, meta))
    return out


def flow_activity(flow, info, sessions=None):
    """Why the flow still runs (empty: it ended or was left): claims, questions, sessions, steps."""
    why = []
    if info.get('state') == DONE:
        return why
    sessions = flow_sessions(flow) if sessions is None else sessions
    active = sorted(k for k, w in (info.get('workers') or {}).items() if w.get('state') == 'active')
    if active:
        why.append(f"active worker(s) {', '.join(active)}")
    queue = queue_summary(flow)
    if queue['open']:
        why.append(f"{queue['open']} open question(s)")
    live = [s['session'] for s in sessions if s['alive']]
    if live:
        why.append(f'{len(live)} live session(s)')
    left = [sid for sid, s in (info.get('steps') or {}).items() if s.get('state') in WORK_LEFT]
    if left and info.get('state') not in ('stopping', 'stopped'):  # a stop leaves stories as they are
        why.append(f"stories left: {', '.join(left)}")
    return why


def same_checkout(info, common_dir, cache):
    """True when the flow was started in the repository whose common Git folder is common_dir."""
    if info.get('git_dir'):
        return Path(info['git_dir']) == common_dir
    repo = info.get('repo')
    if repo not in cache:
        cache[repo] = common.git_common_dir(repo) if repo and Path(repo).is_dir() else None
    return cache[repo] == common_dir


def recent_folders(root, limit):
    """The flow folders of root, the last changed first (all of them without a limit)."""
    def changed(folder):
        try:
            return folder.stat().st_mtime
        except OSError:
            return 0
    folders = sorted(root.iterdir(), key=changed, reverse=True) if root.is_dir() else []
    return folders[:limit] if limit else folders


def flow_list(repo=None, active_only=False, limit=None):
    """The flows of a repository (the main checkout or any linked worktree), newest first.

    repo is a folder of the repository (default: the current folder); outside a repository
    every flow is listed. With active_only, only flows that still run. With limit, only the
    limit flow folders changed last are read (the hooks run on every prompt).
    """
    root = common.state_root() / 'flows'
    common_dir = common.git_common_dir(repo) if repo or common.git_root() else None
    if repo and common_dir is None:
        raise FlowError(f'not a git repository: {repo}')
    found, cache, index = [], {}, None
    for folder in recent_folders(root, limit):
        info = load_flow(folder.name)
        if info is None or (common_dir and not same_checkout(info, common_dir, cache)):
            continue
        index = sessions_by_flow() if index is None else index
        sessions = index.get(folder.name, [])
        why = flow_activity(folder.name, info, sessions)
        if active_only and not why:
            continue
        steps = info.get('steps') or {}
        queue = queue_summary(folder.name)
        found.append({
            'flow': folder.name, 'kind': info.get('kind'), 'stage': info.get('stage'),
            'state': info.get('state') or 'active', 'task': info.get('task'),
            'repo': info.get('repo'), 'owner': info.get('owner'),
            'created': info.get('created'), 'created_iso': info.get('created_iso'),
            'active': bool(why), 'why_active': why, **watcher_state(folder.name),
            'open_questions': queue['open'], 'head': queue['head'],
            'stories': {'done': sum(s.get('state') == 'done' for s in steps.values()),
                        'total': len(steps)} if steps else None,
            'sessions': [x['session'] for x in sessions],
            'next': f'flow next --flow {folder.name}'})
    found.sort(key=lambda f: f.get('created') or 0, reverse=True)
    return found


def cmd_flow_list(args):
    def listed():
        flows = flow_list(args.repo, args.active)
        return {'repo': args.repo or common.git_root(), 'active_only': bool(args.active),
                'count': len(flows), 'flows': flows}
    run_flow_command(listed)


def cmd_flow_next(args):
    """The one call of the orchestrator chat: block until the flow needs it, then print text."""
    def show(out):
        if args.json:
            emit(out)
        else:
            print(flow_text(out))
        sys.stdout.flush()  # out of this process before the cursors move

    try:
        out = flow_next(args.flow, args.timeout, show)
    except (FlowError, common.LockTimeout) as exc:
        die(str(exc))
    if out is None:
        print(f'flow {args.flow}: a newer watch took over; nothing to report')
        who = termlease.holder(args.flow)
        if who['kind'] == termlease.TERMINAL and not args.json:
            print(termlease.chat_takeover_text(args.flow, who))

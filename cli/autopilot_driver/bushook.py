"""The proof for `doctor` that the chat hook of the plugin runs (`plugin/scripts/bus_hook.py`).

The hook leaves a mark for its host in the outbox, and the supervisor saves the host in `hook_marks`
of state.json. So the newest session that can say something about a host is the proof:

- `ran`: the host is in `hook_marks`.
- `no mark`: the host is the executor of a `done` session with `hook_marks`, and it is not in the list.
- `no run`: no session says anything.

A session with no `hook_marks` is from before the hook or had no outbox, so it proves nothing. The
records are only read: nothing restores a lost one, and a record that cannot be read proves nothing.
"""
from . import common

HOSTS = 'claude', 'codex'

ADVICE = {
    'claude': ('Claude Code', 'Install or update the autopilot plugin. Only messages during a task '
                              'need the plugin: `autopilot-bus read` works without it'),
    'codex': ('Codex', 'Update the autopilot plugin, start `codex`, run `/hooks` and trust the '
                       'autopilot hooks. Do this again after each plugin update'),
}


def _created(meta):
    """The start time of a session, or 0 for a record with none."""
    created = meta.get('created')
    return created if isinstance(created, (int, float)) else 0


def proofs():
    """{host: {'state': 'ran' | 'no mark' | 'no run', 'session': id, 'time': start of the session}}
    from the sessions of all repositories. With no run, the session and the time are None."""
    found = {}
    try:
        folders = list((common.state_root() / 'sessions').iterdir())
    except OSError:
        folders = []
    sessions = [(sdir, common.read_dict(sdir / 'session.json')) for sdir in folders]
    # not by the id: it has the local time in seconds, so its order can be wrong
    sessions.sort(key=lambda entry: (_created(entry[1]), entry[0].name), reverse=True)
    for sdir, meta in sessions:
        if len(found) == len(HOSTS):
            break
        state = common.read_dict(sdir / 'state.json')
        marks = state.get('hook_marks')
        if not isinstance(marks, list):
            continue
        for host in HOSTS:
            if host in marks:
                word = 'ran'
            elif meta.get('executor') == host and state.get('status') == 'done':
                word = 'no mark'
            else:
                continue
            found.setdefault(host, {'state': word, 'session': sdir.name,
                                    'time': meta.get('created_iso')})
    none = {'state': 'no run', 'session': None, 'time': None}
    return {host: found.get(host) or dict(none) for host in HOSTS}


def report():
    """(the field `bus_hook` of `doctor`, its warnings: one for each host with `no mark`). The chat is
    help only, so no line is a setup item."""
    result = proofs()
    lines = [f"chat hook: it left no mark in the {ADVICE[host][0]} session "
             f"{proof['session']}, so a new message may not show during a task. {ADVICE[host][1]}"
             for host, proof in result.items() if proof['state'] == 'no mark']
    return result, lines

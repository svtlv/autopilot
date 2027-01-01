#!/usr/bin/env python3
"""The `PostToolUse` hook of the team chat: it shows a new message to an agent during a task.

    tool call ─► bus.sh ─► bus_hook.py ─► outbox/hook-<host>  (the mark: the hook ran)
                                  └─────► outbox/new ─► stdout ─► the context of the agent

Note: the supervisor of a run writes `new` with the complete answer of the hook. This script only
moves the file, prints it, removes it and leaves one mark for its host. It calls no CLI, and it reads
no file outside the outbox.

- `AUTOPILOT_BUS_DIR` names the outbox. With no outbox folder, the hook does nothing.
- Codex input has the field `turn_id`. Claude Code input has no such field.
- A subagent gets nothing: only its input has the field `agent_id`.
- The agent can write the outbox. So the hook prints a regular file of `MAX_BYTES` at most, and it
  follows no link.
- The rename makes the message show one time, also when two tool calls end together.
- The hook never stops a tool call: each problem ends it with no output and exit code 0.
"""
import json
import os
import secrets
import stat
import sys

BUS_ENV = 'AUTOPILOT_BUS_DIR'
NEW = 'new'
MAX_BYTES = 64 * 1024
READ_FLAGS = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0) \
    | getattr(os, 'O_BINARY', 0)


def leave_mark(path):
    """Create the mark of the host. An entry that is there stays."""
    try:
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except OSError:
        pass


def read_answer(path):
    """The bytes of a regular file of MAX_BYTES at most, or None."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):  # a link, a FIFO or a folder
            return None
        with os.fdopen(os.open(path, READ_FLAGS), 'rb') as fh:
            data = fh.read(MAX_BYTES + 1)
    except OSError:
        return None
    return data if len(data) <= MAX_BYTES else None


def show(outbox, raw, out):
    """One hook call. raw: the bytes of the hook input; out: the binary output."""
    try:
        found = json.loads(raw)
    except (ValueError, RecursionError):
        return
    if not isinstance(found, dict):
        return
    host = 'codex' if 'turn_id' in found else 'claude'
    leave_mark(os.path.join(outbox, f'hook-{host}'))
    if found.get('agent_id'):
        return
    taken = os.path.join(outbox, f'.shown-{secrets.token_hex(8)}')
    try:
        os.rename(os.path.join(outbox, NEW), taken)
    except OSError:  # no message, or another call took it
        return
    answer = read_answer(taken)
    if answer:
        out.write(answer)
        out.flush()
    try:
        os.unlink(taken)
    except OSError:
        pass


def main(environ=os.environ, stdin=None, stdout=None):
    outbox = environ.get(BUS_ENV)
    if outbox and os.path.isdir(outbox):
        show(outbox, (stdin or sys.stdin.buffer).read(), stdout or sys.stdout.buffer)


if __name__ == '__main__':
    try:
        main()
    except Exception:  # the chat is help only: a problem of the hook never stops the agent
        pass
    sys.exit(0)

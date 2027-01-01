#!/usr/bin/env python3
"""The `PostToolUse` hook of the team chat: it shows a new message to an agent during a task.

    tool call ─► bus.sh ─► bus_hook.py ─► outbox/hook-<host>  (the mark: the hook ran)
                                  └─────► outbox/new ─► stdout ─► the context of the agent

Note: the supervisor of a run writes `new` in the form of a hook answer. This script moves the file,
prints a new answer with its text, removes it and leaves one mark for its host. It calls no CLI, and it
touches no file outside the outbox.

- `AUTOPILOT_BUS_DIR` names the outbox. With no outbox folder, the hook does nothing.
- Codex input has the field `turn_id`. Claude Code input has no such field.
- A subagent gets nothing: only its input has the field `agent_id`.
- The agent can write the outbox. So the hook takes only the text of `additionalContext`, from a
  regular file of `MAX_BYTES` at most. It follows no link, also not one in place of the outbox
  or of the run folder that holds it.
- The rename makes the message show one time, also when two tool calls end together.
- The hook never stops a tool call: each problem ends it with no output and exit code 0.
"""
import contextlib
import json
import os
import secrets
import stat
import sys

BUS_ENV = 'AUTOPILOT_BUS_DIR'
NEW = 'new'
MAX_BYTES = 64 * 1024
REPARSE_POINT = 0x400  # Windows: a link or a junction
FOLDER_FLAGS = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)
READ_FLAGS = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0) \
    | getattr(os, 'O_BINARY', 0)


@contextlib.contextmanager
def opened(outbox):
    """(folder, fd) of the outbox. An entry is `os.path.join(folder, name)` with `dir_fd=fd`.

    The agent can also write the run folder that holds the outbox, so the check starts there.
    POSIX: fd is the open outbox and folder is empty, so a later swap of a folder has no effect.
    Windows has no such call: fd is None, and a swap between this check and the use is a known limit.
    OSError for a link, a junction and each other thing that is no folder."""
    run, name = os.path.split(os.path.abspath(outbox))
    if os.open not in os.supports_dir_fd:
        for path in (run, outbox):
            found = os.lstat(path)
            if not stat.S_ISDIR(found.st_mode) \
                    or getattr(found, 'st_file_attributes', 0) & REPARSE_POINT:
                raise NotADirectoryError('a link or no folder')
        yield outbox, None
        return
    run_fd = os.open(run, FOLDER_FLAGS)
    try:
        fd = os.open(name, FOLDER_FLAGS, dir_fd=run_fd)
    finally:
        os.close(run_fd)
    try:
        yield '', fd
    finally:
        os.close(fd)


def leave_mark(path, fd):
    """Create the mark of the host. An entry that is there stays.

    Windows: an exclusive create follows a link with no target, so the look comes first."""
    try:
        os.lstat(path, dir_fd=fd)
        return
    except FileNotFoundError:
        pass
    except OSError:
        return
    try:
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd))
    except OSError:
        pass


def read_text(path, fd):
    """The text for the agent in a regular file of MAX_BYTES at most, or None."""
    try:
        if not stat.S_ISREG(os.lstat(path, dir_fd=fd).st_mode):  # a link, a FIFO or a folder
            return None
        with os.fdopen(os.open(path, READ_FLAGS, dir_fd=fd), 'rb') as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):  # the agent changed the entry
                return None
            data = fh.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return None
        text = json.loads(data)['hookSpecificOutput']['additionalContext']
    except (OSError, ValueError, RecursionError, KeyError, TypeError, IndexError):
        return None
    return text if isinstance(text, str) else None


def show(outbox, raw, out):
    """One hook call. raw: the bytes of the hook input; out: the binary output."""
    try:
        found = json.loads(raw)
    except (ValueError, RecursionError):
        return
    if not isinstance(found, dict):
        return
    host = 'codex' if 'turn_id' in found else 'claude'
    with opened(outbox) as (folder, fd):
        leave_mark(os.path.join(folder, f'hook-{host}'), fd)
        if found.get('agent_id'):
            return
        taken = os.path.join(folder, f'.shown-{secrets.token_hex(8)}')
        try:
            os.rename(os.path.join(folder, NEW), taken, src_dir_fd=fd, dst_dir_fd=fd)
        except OSError:  # no message, or another call took it
            return
        text = read_text(taken, fd)
        if text:
            # a new answer: another field of the file, such as `continue`, could stop the agent
            out.write(json.dumps({'hookSpecificOutput': {
                'hookEventName': 'PostToolUse', 'additionalContext': text}}).encode())
            out.flush()
        try:
            os.unlink(taken, dir_fd=fd)
        except OSError:
            pass


def main(environ=os.environ, stdin=None, stdout=None):
    outbox = environ.get(BUS_ENV)
    if outbox:
        try:
            show(outbox, (stdin or sys.stdin.buffer).read(), stdout or sys.stdout.buffer)
        except OSError:  # no outbox, or one that is a link
            pass


if __name__ == '__main__':
    try:
        main()
    except Exception:  # the chat is help only: a problem of the hook never stops the agent
        pass
    sys.exit(0)

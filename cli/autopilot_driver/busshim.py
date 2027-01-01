"""The command `autopilot-bus` of an agent in a run: it writes a request and prints the answer.

    who | read [--search [TEXT] [--all]] | say [--to ADDRESS] [TEXT]
        │
        ├─ outbox/req/ID.json ─► the supervisor ─► outbox/ans/ID.json ─► print, then remove it
        ├─ no right to write ──► print the digest: outbox/who.txt or read.txt
        └─ no answer in 10 s ──► say so, and the agent goes on

Note: the shim file in `bin` of a run, or of a decision model, holds the path of the outbox and starts
`AP _shim`, which calls `main`. The command knows no other path: not the bus folder, the session or
the state folder. The supervisor sets the author.

A side task has no supervisor. Its shim has the same file names, but it gives the name SIDE and the
task folder to `AP _shim`, and `busside` does the command with the parser and the texts of this
module.

- The answer file goes only after the print. So the supervisor knows that the agent got the answer,
  and it can move the read mark. An answer that comes after the wait stays there.
- After the wait, a `say` request stays, and the supervisor posts it later. Each other request goes.
- An agent that cannot write (a reviewer in a read-only sandbox) gets `who` and `read` from the
  digest. It cannot search or post.
- The text is one argument, also one that starts with `-`. With no text argument, `say` and
  `--search` read standard input. Only `--all` alone after `--search` is the option.
- `NO_TEXT` comes from the `.cmd` shim: `cmd.exe` changes a `%` or a `"` in an argument, so there the
  text comes from standard input only.
- The exit code is 2 for a wrong command line, else 0: the chat is help, and no agent stops for it.

Layer: it imports `common` and `outbox`. `busside`, `sessions`, `side`, `supervisor.bus` and
`supervisor.survive` import it.
"""
import contextlib
import json
import os
import shlex
import sys
import threading
import time
from pathlib import Path

from . import common, outbox

NAME = 'autopilot-bus'
SIDE = 'autopilot-bus-side'  # what the shim of a side task gives to `_shim`
NO_TEXT = '--no-text'  # the flag of the `.cmd` shim, before the arguments of the agent
WAIT_S = 10  # for the answer, and for the end of standard input
POLL_S = 0.1
GO_ON = 'Go on with your work.'
USAGE = f'usage: {NAME} who | read [--search [TEXT] [--all]] | say [--to ADDRESS] [TEXT]'
READ_ONLY = f'You cannot write here (read-only), so you can only use `who` and `read`. {GO_ON}'
NO_CHAT = f'The team chat is not available now. {GO_ON}'
NO_ANSWER = f'The team chat did not answer in time. {GO_ON}'
WAITS = f'No answer yet. Your message waits, and it goes out later. Do not send it again. {GO_ON}'


class Refused(ValueError):
    """A command line or a text that the command does not take."""


def file_names():
    """The names of the shim files. Git Bash on Windows takes the one with no ending."""
    return [NAME, f'{NAME}.cmd'] if common.WINDOWS else [NAME]


def shims(call):
    """{file name: text} of the shim files. call: the words of the command, up to the outbox."""
    texts, more = {}, ''
    if common.WINDOWS:
        words = ' '.join(f'"{word}"' for word in call).replace('%', '%%')
        texts[f'{NAME}.cmd'] = f'@echo off\r\n@{words} {NO_TEXT} %*\r\nexit /b %ERRORLEVEL%\r\n'
        call = [word.replace('\\', '/') for word in call]
        # else Git Bash makes a Windows path of a text that starts with `/`
        more = "export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'\n"
    texts[NAME] = f'#!/bin/sh\n{more}exec {shlex.join(call)} "$@"\n'
    return texts


def write(bindir, folder, name=NAME):
    """Write the shim files of the command into bindir. The shim starts the entry file with this
    Python. name: NAME with the outbox folder of a run, or SIDE with the folder of a side task."""
    call = [sys.executable, '-X', 'utf8', str(common.SCRIPT), '_shim', name, str(folder)]
    for name, text in shims(call).items():
        common.write_text_atomic(bindir / name, text)
        (bindir / name).chmod(0o755)


def _typed():
    """The text on standard input."""
    if sys.stdin is None or sys.stdin.isatty():
        raise Refused(f'There is no text. Give it on standard input.\n{USAGE}')
    got, fd = bytearray(), sys.stdin.fileno()

    def read():
        with contextlib.suppress(OSError):
            while len(got) <= outbox.MAX_BYTES:
                part = os.read(fd, outbox.MAX_BYTES + 1 - len(got))
                if not part:
                    break
                got.extend(part)

    # in a thread: a tool can leave the input open with no text, and the agent never waits for that
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(WAIT_S)
    if reader.is_alive():
        raise Refused(f'Standard input did not end, so there is no text. {GO_ON}')
    return got.decode('utf-8-sig', 'replace')


def parse(args):
    """The arguments of `outbox.request` for the command line of the agent."""
    no_text = args[:1] == [NO_TEXT]
    command, *rest = (args[1:] if no_text else args) or ['']
    more = {}
    if command in (outbox.WHO, outbox.READ) and not rest:
        return {'command': command}
    if command == outbox.READ and rest[0] == '--search':
        command, rest = outbox.SEARCH, rest[1:]
        if rest[-1:] == ['--all']:
            more['everywhere'], rest = True, rest[:-1]
    elif command == outbox.SAY:
        if rest[:1] == ['--to']:
            more['to'], rest = ''.join(rest[1:2]), rest[2:]
            if not more['to']:
                raise Refused(USAGE)
    else:
        raise Refused(USAGE)
    if len(rest) > 1:
        raise Refused(f'Give the text as one argument, in quotes.\n{USAGE}')
    if rest and no_text:
        raise Refused('This shell can change a text argument. Give the text on standard input.\n'
                      f'{USAGE}')
    found = {'command': command, 'text': rest[0] if rest else _typed(), **more}
    if len(outbox.request(**found)) > outbox.MAX_BYTES:  # the limit of an outbox entry
        raise Refused(f'The text is too long. {GO_ON}')
    return found


def _digest(folder, command):
    """What an agent gets that cannot write a request."""
    name = {outbox.WHO: outbox.WHO_TEXT, outbox.READ: outbox.READ_TEXT}.get(command)
    try:
        return (folder / name).read_text(encoding='utf-8') if name else READ_ONLY
    except OSError:
        return NO_CHAT


def _answer(path):
    """The text of the answer file, or None after the wait."""
    end = time.monotonic() + WAIT_S
    while True:
        # no file yet, or Windows holds the new one for a moment
        with contextlib.suppress(OSError):
            return json.loads(path.read_bytes())['text']
        if time.monotonic() >= end:
            return None
        time.sleep(POLL_S)


def _ask(folder, request):
    """Send the request to the outbox folder, and print the answer."""
    command, raw = request['command'], outbox.request(**request)
    name = f'{outbox.new_id()}.json'
    asked, answered = folder / outbox.REQUESTS / name, folder / outbox.ANSWERS / name
    if not asked.parent.is_dir():  # the run ended: a write would make the folder again
        print(NO_CHAT)
        return
    try:
        common.atomic_write(asked, raw)
    except OSError:
        print(_digest(folder, command))
        return
    text = _answer(answered)
    if text is not None:
        print(text, flush=True)
        done = answered
    elif command == outbox.SAY:
        print(WAITS)
        return
    else:
        print(NO_ANSWER)
        done = asked
    with contextlib.suppress(OSError):
        done.unlink()


def main(folder, args):
    """Run the command line args of an agent for the outbox folder; the exit code."""
    try:
        _ask(Path(folder), parse(list(args)))
    except Refused as exc:
        print(exc)
        return 2
    return 0

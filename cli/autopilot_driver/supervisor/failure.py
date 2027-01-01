"""Why an attempt of the runner failed, and the loss of the thread that reads its output.

The output reader (`reader` in scan.py) is a thread of its own. When it ends too early, nobody sees a
prompt, a limit or the end of a task. The attempt loop looks for that:

    the reader got an error                                  ─► stop the runner
    the output ended, the runner lives READER_WAIT_S more    ─► stop the runner
    the runner exited                                        ─► wait READER_WAIT_S at most for the
                                                                last lines, then look again
    an old reader holds its line for SCAN_WAIT_S at a retry  ─► start no runner

A lost reader is a `transient` failure with fixed text, also after exit code 0: the lines that nobody
read can hold a failure. The normal restart path starts the runner again, and that uses one restart.
"""
import sys
import time
import traceback

from .. import loginwait, netwait
from ..common import clean_line
from ..patterns import ERROR_RE, EXIT_RE, FAILED_FOOTER_RE, FATAL_RE, STRONG_LIMIT_RE

READER_WAIT_S = 5  # the longest time between the end of the output and the end of the runner
READER_FAILED = 'the reader of the runner output failed'
OUTPUT_ENDED = 'the runner went on after the end of its output'
READER_STUCK = 'the reader of the last runner does not end its line'


class FailureMixin:
    """The category of a failed attempt, its lost output reader and the restarts that count."""

    def note_lost_reader(self, attempt, exc):
        """The reader of `attempt` ends with exc. supervisor.log gets the type and the code lines
        only: the message of an exception can hold text of the runner, and so a secret."""
        self.lost_readers[attempt] = READER_FAILED  # first: the print can fail too
        trace = ''.join(traceback.format_tb(exc.__traceback__))
        print(f'{READER_FAILED}: {type(exc).__name__}\n{trace}', file=sys.stderr, flush=True)

    def lost_reader(self):
        """The error text when the output reader of this attempt is lost, else None. A late error
        of an old runner has the number of another attempt."""
        return self.lost_readers.get(self.state['attempt'])

    def reader_gone(self):
        """True when nobody reads the output of the runner any more, and the runner lives on."""
        if not self.lost_reader() and self.reading and not self.reading.is_alive():
            # a runner that exits closes its output first: this can be a normal end
            self.output_ended = self.output_ended or time.monotonic()
            if time.monotonic() - self.output_ended >= READER_WAIT_S:
                self.lost_readers[self.state['attempt']] = OUTPUT_ENDED
        return self.lost_reader() is not None

    def drain_reader(self):
        """The runner exited: let the reader take the last lines. The wait has an end, because a
        process that the runner left behind can hold the pipe open."""
        if self.reading:
            self.reading.join(READER_WAIT_S)

    def classify(self):
        """(category, error text) of the attempt that failed."""
        if self.lost_reader():  # the last lines are missing: the lines before them prove nothing
            self.refused_login = self.cut_off = None
            return 'transient', self.lost_reader()
        with self.lock:
            lines = [clean_line(l) for l in self.buf.splitlines()[-80:]]
        lines = [l for l in lines if l]
        failed = next((l for l in reversed(lines) if FAILED_FOOTER_RE.match(l)), None)
        err = failed or next((l for l in reversed(lines) if ERROR_RE.search(l)), None) \
            or next((l for l in reversed(lines) if EXIT_RE.search(l)), None)
        err = err or (lines[-1] if lines else 'exited without output')
        text = '\n'.join(lines[-30:])
        # before `fatal`, which has "authentication": a login that stopped working pauses the
        # run. The error is fixed text: the lines of the runner can hold an account name
        section = self.state.get('section')
        # in an external review each step that is not Claude's is the reviewer's
        reviewer = self.state.get('phase') == 'external review' \
            and not (section or '').startswith('claude')
        self.refused_login = loginwait.failed_tool(
            lines, 'codex' if reviewer or self.codex_step(section) else 'claude')
        if self.refused_login:
            return 'login', f'the {self.refused_login} login does not work'
        self.cut_off = netwait.failed_tool(lines)
        if self.cut_off:
            return 'network', netwait.error_text(self.cut_off)
        if FATAL_RE.search(text):
            return 'fatal', err
        # a runner that failed before it came to a restored limit did not fail because of it
        kept, self.limit_kept = self.limit_kept, False
        if (self.state.get('limit') and not kept) or STRONG_LIMIT_RE.search(text):
            limit_line = (self.state.get('limit') or {}).get('message')
            return 'limit', limit_line or err
        return 'transient', err

    def tries_used(self):
        """The restarts that count for the limit of the session: a check of a usage limit whose
        reset is not known uses none."""
        return len([r for r in self.state['restarts'] if r['category'] != 'limit'])

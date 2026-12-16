"""The update block: the progress lines of one `next` or `flow next` return as one text block.

`block_lines` makes the block that the chat posts as it is: a marker line, the lines in one fenced
`text` code block, a marker line. `fenced_bodies` is the scanner that the Stop hook uses to see
which lines of the last message of the chat are inside a fenced block. Both work on plain text and
read no state, so `watch`, `flowtext` and `hooks` can all import this module.

Imports nothing from the package.
"""
import re

OPEN_MARK = ('----- update lines to post (post this block as is in the last message, then add 1 to '
             '3 short plain sentences below it; a question stays last) -----')
CLOSE_MARK = '----- end of update lines -----'
MIN_FENCE = 3

FENCE_OPEN = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
FENCE_CLOSE = {'`': re.compile(r'^ {0,3}(`{3,})[ \t]*$'), '~': re.compile(r'^ {0,3}(~{3,})[ \t]*$')}


def fence_for(lines):
    """A fence of backticks that is longer than each run of backticks in the lines (3 or more)."""
    longest = max((len(run) for line in lines for run in re.findall(r'`+', line)), default=0)
    return '`' * max(MIN_FENCE, longest + 1)


def block_lines(lines):
    """The marker line, the fenced `text` block with all the lines in order, the marker line.
    An entry of lines may hold more lines (a `Plan:` line); they stay in the block as written.
    No lines give no block."""
    lines = [line for line in lines or [] if line]
    if not lines:
        return []
    fence = fence_for(lines)
    return [OPEN_MARK, f'{fence}text', *lines, fence, CLOSE_MARK]


def fenced_bodies(text):
    """The body of each fenced code block of text, as one string for each block.

    A fence is 3 or more backticks or `~` with an indent of up to 3 spaces. The same character,
    with the same length or longer, closes it. A block that nothing closes runs to the end of the
    text, as a Markdown reader shows it. The info string of a backtick fence holds no backtick.
    """
    bodies, fence, body = [], None, []
    for line in (text or '').splitlines():
        if fence is None:
            found = FENCE_OPEN.match(line)
            if found and not (found.group(1)[0] == '`' and '`' in found.group(2)):
                fence, body = found.group(1), []
            continue
        closing = FENCE_CLOSE[fence[0]].match(line)
        if closing and len(closing.group(1)) >= len(fence):
            bodies.append('\n'.join(body))
            fence = None
        else:
            body.append(line)
    if fence is not None:
        bodies.append('\n'.join(body))
    return bodies

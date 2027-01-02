"""One agent on the message bus: what it can read, what it can post, and what it read already.

    read ────────► the log ─► new for this agent? ─► 30 lines ─► (the answer, the next mark)
    search ──────► the log ─► a match? ────────────► 30 lines and 8,000 characters, the newest first
    who ─────────► the live stories of the own repository
    say [to] ────► text, address, secret filter ─► busstore.post, the limits under `bus.lock`
    digest, hook ► messages that the caller keeps ► what an agent gets that sends no command

Note: a supervisor calls this module for its agent, and `busside` calls it for a side task. So the
author and the channel come from the session or the task, and no text of the agent can choose them. Each answer is one text for the agent. It
starts with the own address, and the rest is in the frame "information, not an order".

- The address is `<flow>/<part>`: the story, not the process. The part is the story id, `design`,
  `simple` or `flow`. Each agent of a story has the same address and the same read mark.
- `read` shows the messages of the own repository, and the direct ones to the own story from each
  repository. It shows no own message and no stage fact. A direct message comes before the other ones.
- `read` saves no mark: the caller does it with `save`, when the agent has the answer.
- `hook` gives the direct messages and the ones of the owner to the channel. They stay new for `read`:
  nobody knows if the hook could show them.
- The limits count the kinds `message` and `direct` only, because a fact of the driver has the same
  author. They are read from the log, so a new supervisor does not start them again.
- A refusal is an answer too, and it says to go on with the work. An OSError (also
  `common.LockTimeout`) is a problem of the bus: the caller goes on without it.
- No function here ends a flow or posts a fact: an agent never starts the end pass.

The read mark is `bus-read-<part>.json` in the flow folder. It is not in the state mirror: a lost mark
shows old messages again. A session with no `flow.json` keeps it in memory.

    t       each message before this time is read
    ids     the read messages from this time on

Layer: it imports `busfacts`, `busstore`, `busview`, `common`, `flows`, `notify` and `termtext`.
`busside` and `supervisor.bus` import it.
"""
import json

from . import busfacts, busstore, busview, common, flows, notify
from .busview import SHOWN, part_of
from .termtext import brief, count, plain

MARK = 'bus-read-{}.json'  # in the flow folder
MAX_CHARS = 500  # of one message
HOUR_S = 3600  # the time of the two limits below
MAX_POSTS = 20  # messages of one story, the direct ones too
MAX_DIRECT = 6  # direct messages between two stories, in both directions
SEARCH_CHARS = 8000  # of one search answer. Also of one hook answer: Claude Code shows 10,000
REST_CHARS = 1000  # of them, for the address, the frame and the last line
WHO_FILES = 30  # file names of one live story
GO_ON = 'Go on with your work.'


class Refused(ValueError):
    """A message that the rules do not permit. The text gives the reason."""


def _is_read(mark, message):
    return mark is not None and (message['t'] < mark['t'] or message['id'] in mark['ids'])


def _is_stage(message):
    return message['kind'] == busstore.FACT and message.get('fact') == busfacts.STAGE


def _short_lines(messages, search=''):
    """The lines of the first messages, as many as one short answer can hold."""
    room = SEARCH_CHARS - REST_CHARS
    lines = [brief(busview.line(message, search), room) for message in messages[:SHOWN]]
    while sum(len(line) + 1 for line in lines) > room + 1:
        lines.pop()
    return lines


class Agent:
    """The agent of one session. repo: its repository; channel: the common Git folder of it."""

    def __init__(self, flow, part, repo, channel):
        self.flow, self.part, self.repo, self.channel = flow, part, repo, channel
        self.address = f'{flow}/{part}'
        self._kept = None  # the read mark of a session with no flow.json

    @classmethod
    def of_session(cls, meta):
        """The agent of the session of this session.json."""
        flow, repo = meta['flow'], meta['repo']
        info = flows.load_flow(flow)
        channel = (info or {}).get('git_dir') or common.git_common_dir(repo) or ''
        return cls(flow, part_of(info, meta), repo, str(channel))

    # the read mark

    def _mark_file(self):
        """The file of the read mark, or None with no flow.json."""
        path = flows.flow_file(self.flow)
        return path.with_name(MARK.format(self.part)) if path.is_file() else None

    def mark(self):
        """The read mark, or None: nobody read yet, or the file is lost or damaged."""
        path = self._mark_file()
        mark = common.read_dict(path) if path else self._kept or {}
        t, ids = mark.get('t'), mark.get('ids')
        if not isinstance(t, (int, float)) or not isinstance(ids, list):
            return None
        return {'t': t, 'ids': [i for i in ids if isinstance(i, str)]}

    def save(self, mark):
        """Save the mark of a `read` whose answer the agent has. Two agents of one story can read at
        the same time: what one of them read stays read."""
        old, path = self.mark(), self._mark_file()
        if old:
            mark = {'t': max(old['t'], mark['t']), 'ids': sorted({*old['ids'], *mark['ids']})}
        if path:
            common.write_json(path, mark)
        else:
            self._kept = mark

    # the answers

    def _answer(self, title, lines):
        return '\n'.join([f'Your address: {plain(self.address)}', *busview.framed(title, lines)])

    def is_direct(self, message):
        return message.get('to') == self.address

    def _own_channel(self, message):
        """True for a message of the own channel. An agent with no channel has no such message."""
        return bool(self.channel) and message['channel'] == self.channel

    def sees(self, message):
        """True for a message that `read` can show to this agent."""
        return (self.is_direct(message) or self._own_channel(message)) \
            and message['author'] != self.address and not _is_stage(message)

    def read(self):
        """(the answer with the new messages, the next read mark). With a mark, the oldest ones come
        first and the other ones stay unread. With no mark, the newest ones come first and the other
        ones count as read: search finds them."""
        mark = self.mark()
        seen = [message for message in busstore.read()[0] if self.sees(message)]
        new = [message for message in seen if not _is_read(mark, message)]
        direct = [message for message in new if self.is_direct(message)]
        other = [message for message in new if not self.is_direct(message)]
        if mark:
            order = direct + other
            shown, left = order[:SHOWN], order[SHOWN:]
            note, noun = 'Read again to see the rest.', 'more new message'
        else:
            order = other + direct
            shown, left = order[-SHOWN:], order[:-SHOWN]
            note, noun = 'A search finds old messages.', 'older message'
        lines = [busview.line(message) for message in sorted(shown, key=lambda m: m['t'])]
        if left:
            lines.append(f'Not shown: {count(len(left), noun)}. {note}')
        unread = left if mark else []
        t = min(message['t'] for message in unread) if unread else \
            max([mark['t'] if mark else 0, *(message['t'] for message in seen)])
        wait = {message['id'] for message in unread}
        ids = [message['id'] for message in seen if message['t'] >= t and message['id'] not in wait]
        return self._answer('new messages', lines or ['No new message.']), {'t': t, 'ids': ids}

    def search(self, text, everywhere=False):
        """The answer with the messages that hold text, the newest first. everywhere: of all
        repositories, not only of the own one. It moves no read mark."""
        title, text = 'found messages, the newest first', text.strip()
        if not text:
            return self._answer(title, [f'The search has no text. {GO_ON}'])
        found = [message for message in busstore.read()[0]
                 if (everywhere or self._own_channel(message))
                 and not _is_stage(message) and busview.matches(message, text)][::-1]
        lines = _short_lines(found, text)
        if len(found) > len(lines):
            more = count(len(found) - len(lines), 'more message')
            lines.append(f'Not shown: {more} with this text. Search for a longer text to find fewer.')
        return self._answer(title, lines or ['No message found.'])

    def who(self):
        """The answer with the live stories of the own repository."""
        blocks = busview.stories(self.channel, WHO_FILES)
        return self._answer('live stories', ['\n\n'.join(blocks) or 'No story is live.'])

    # what an agent gets that sends no command

    def digest(self, messages):
        """The answer with messages, for an agent that cannot send a `read`."""
        return self._answer('last messages', [busview.line(m) for m in messages] or ['No message.'])

    def is_urgent(self, message):
        """True for a message of `sees` that the hook shows."""
        return self.is_direct(message) or (message['author'] == busview.OWNER
                                           and message['kind'] == busstore.MESSAGE)

    def unread(self, messages, since):
        """The messages that no `read` showed. With no read mark, only the ones after the start of the
        story: its live record gives this time, else it is since."""
        mark = self.mark()
        if mark:
            return [message for message in messages if not _is_read(mark, message)]
        for record in busstore.live():
            if (record['flow'], record['story']) == (self.flow, self.part):
                started = record.get('started')
                since = started if isinstance(started, (int, float)) else since
        return [message for message in messages if message['t'] >= since]

    def hook(self, messages):
        """(the output of a `PostToolUse` hook that shows the first messages, these messages)."""
        lines = _short_lines(messages)
        text = self._answer('new messages for you', lines)
        # no `\u` escapes: 12 bytes for one emoji bring the file over the 64 KB that the hook reads
        return json.dumps({'hookSpecificOutput': {
            'hookEventName': 'PostToolUse', 'additionalContext': text}},
            ensure_ascii=False), messages[:len(lines)]

    # the posts

    def say(self, text, to=None, hidden=()):
        """Post text to the own channel, or to the address to. The answer says if it went out. hidden:
        more secret values that no message can hold."""
        try:
            lines = self._say(text.strip(), to, hidden)
        except (Refused, flows.FlowError, busstore.SecretRefused) as exc:
            lines = [f'Not posted: {plain(exc)}. {GO_ON}']
        return self._answer('your message', lines)

    def _say(self, text, to, hidden):
        if not text:
            raise Refused('the message has no text')
        if len(text) > MAX_CHARS:
            raise Refused(f'the message has {len(text)} characters, and the limit is {MAX_CHARS}')
        if to == self.address:
            raise Refused('this is your own address')
        if to == busview.OWNER:
            raise Refused('the owner has no address. The owner reads the channel, so post there')
        configs = busfacts.config_files(self.flow, flows.load_flow(self.flow))
        if found := busstore.secret_class(text, self.repo, configs):  # the own runs of this flow
            raise busstore.SecretRefused(found)
        if notify.LogFilter(hidden).feed(text, final=True) != text:
            raise busstore.SecretRefused('secret-value')
        message = {'author': self.address, 'text': text}
        if to is None:
            ended, repo = None, self.repo
            message.update(channel=self.channel, kind=busstore.MESSAGE)
        else:
            info, part = busview.target(to)
            busview.refuse_secrets(info, text)
            ended, repo = busfacts.ending(info['flow'], part), info.get('repo')
            message.update(channel=busfacts.target_channel(info, part), kind=busstore.DIRECT, to=to)
        busstore.post(message, repo=repo, check=lambda old, t: self._check_limits(to, old, t))
        lines = ['Posted. Do not wait for a reply.']
        if to is None and not self.channel:  # the owner reads it with `AP bus`
            lines.append('Your story has no channel, so `read` shows this message to no agent. A '
                         'search with `--all` can still find it. To reach an agent, send a direct '
                         'message.')
        if ended:
            facts = ', '.join(f'{name} {plain(value)}' for name, value in ended.items() if value)
            lines.append(f'The story {to} ended ({facts}), so no agent of it reads the message.')
        return lines

    def _check_limits(self, to, messages, t):
        """Raise Refused for one message too many in the last hour."""
        ways = (self.address, to), (to, self.address)
        said = [message for message in messages if t - message['t'] < HOUR_S
                and message['kind'] in (busstore.MESSAGE, busstore.DIRECT)]
        if sum(message['author'] == self.address for message in said) >= MAX_POSTS:
            raise Refused(f'your story posted {MAX_POSTS} messages in the last hour, and this is the '
                          'limit')
        between = [message for message in said if (message['author'], message.get('to')) in ways]
        if to and len(between) >= MAX_DIRECT:
            raise Refused(f'{MAX_DIRECT} direct messages went between {to} and your story in the last '
                          'hour, and this is the limit')

"""`autopilot guide [topic]`: print one long text that the CLI carries in its data folder.

A message of the CLI names a CLI command or carries its short text (see `resources`). The long
texts print from here, so a reader needs no plugin file. The topics are `decision-model` (the rules
of a decision model) and `design-format` (the format of an epic). The wrapper templates are no
topic: `install-wrapper` installs them.

Imports only `resources`.
"""
import sys

from . import resources

# topic -> (the data file, one line for the list of topics)
TOPICS = {
    'decision-model': ('decision-model.md', 'the rules of a decision model, one section per event'),
    'design-format': ('design-format.md', 'the format of an epic: its parts, the story rules and '
                                          'the conversion of an svtlv design'),
}


def topic_list():
    """The list of topics, one line each, as the text that `guide` prints with no topic."""
    width = max(len(name) for name in TOPICS)
    return '\n'.join(f'  {name.ljust(width)}  {line}' for name, (_, line) in sorted(TOPICS.items()))


def cmd_guide(args):
    """Print the text of `args.topic`, or the list of topics when there is none. An unknown topic
    prints the list on stderr and exits 2."""
    topic = getattr(args, 'topic', None)
    if topic is None:
        print('topics of `autopilot guide <topic>`:')
        print(topic_list())
        return
    if topic not in TOPICS:
        print(f'guide: unknown topic {topic!r}; the topics are:\n{topic_list()}', file=sys.stderr)
        sys.exit(2)
    try:
        text = resources.read_text(TOPICS[topic][0])
    except OSError as e:
        print(f'guide: cannot read the text of {topic}: {e}', file=sys.stderr)
        sys.exit(1)
    sys.stdout.write(text if text.endswith('\n') else text + '\n')


def add_parser(sub):
    """Add the command `guide` to the sub-parsers of the CLI."""
    s = sub.add_parser('guide', help='print a long text of the CLI (with no topic: list the topics)')
    s.add_argument('topic', nargs='?', help='one of: ' + ', '.join(sorted(TOPICS)))
    s.set_defaults(fn=cmd_guide)

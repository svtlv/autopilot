"""`design create` and `design review`: the design sessions of the runner.

They start `--design <task>` and `--design-review <file>` as supervised sessions of kind `plan`
with the mode `design` or `design-review`, as `plan-review` starts `--plan-review` with the mode
`review`. start_session and launch_session refuse a runner with no design step and a second
active session of the same target.
"""
from pathlib import Path

from . import common
from .common import die
from .plancmd import plan_prompt, with_chat
from .sessions import refuse_launch, require_setup, start_session

# the parts that `design.owner_problems` reads: the template of the runner does not name them. One
# line, because a newline never reaches a runner started through a .cmd file on Windows
OWNER_PARTS = (
    'The epic must also hold these parts for the owner: in each story, one line **Why:** with '
    'the reason for the story and one line **Owner sees:** with what the owner sees after it; in '
    'the table of Open questions, the columns Proposed default and Effect; in the table of '
    'Decision log, the columns Alternatives considered, Why and Decided by (user or agent); and '
    'a section Risks and owner actions.')


def add_parsers(design):
    """The sub-parsers of `design create` and `design review`; design: the `design` sub-parsers."""
    s = design.add_parser('create', help='start the runner design creation (--design) of a task')
    s.add_argument('--desc', required=True, help='the task to design')
    s.add_argument('--flow', required=True, help='the flow that the design belongs to')
    s.add_argument('--max-restarts', type=int)
    s.add_argument('--no-context', action='store_true',
                   help='do not add the context files and the side-finding rule to the task')
    s.set_defaults(fn=cmd_design_create)
    s = design.add_parser('review', help='start the runner review (--design-review) of an '
                                         'existing design (epic) file')
    s.add_argument('file')
    s.add_argument('--flow', help='the flow that the design belongs to (none: a standalone review, '
                                  'watched with `next` as a plan review is)')
    s.add_argument('--max-restarts', type=int)
    s.set_defaults(fn=cmd_design_review)


def start_create(flow, desc, cli_args=(), max_restarts=None, no_context=False, report=False):
    """Start the runner's design creation (--design) of desc: a session of kind plan, mode design.

    Returns the session id. With report=False (the conductor) it prints nothing; a refusal still
    ends with `die` (SystemExit), which the caller catches. The defaults are the ones of
    `design create`. The runner also gets the rules of the team chat and the request for OWNER_PARTS;
    the target of the session stays desc."""
    refuse_launch(flow)
    require_setup(flow, list(cli_args))
    prompt, extra = plan_prompt(desc, common.git_root(), no_context)
    result = start_session('plan', desc, list(cli_args), max_restarts, flow,
                           extra={**extra, 'mode': 'design'},
                           prompt=with_chat(prompt, OWNER_PARTS), report=report)
    return result['session']


def cmd_design_create(args):
    """The runner's design creation (--design) of a task: a session of kind plan, mode design."""
    start_create(args.flow, args.desc, args.cli_args, args.max_restarts, args.no_context,
                 report=True)


def cmd_design_review(args):
    """The runner's review of an existing epic file (--design-review). Any file that the user
    names is reviewed, also one that the user edited after a no: no approval record is read."""
    refuse_launch(args.flow)
    if not Path(args.file).is_file():
        die(f'design file not found: {args.file}')
    require_setup(args.flow, args.cli_args)
    start_session('plan', args.file, args.cli_args, args.max_restarts, args.flow,
                  extra={'mode': 'design-review'})

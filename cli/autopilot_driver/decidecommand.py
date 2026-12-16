"""The command of a decision model start: the program, its rights and the flags of its route
(Story 10).

`decide.new_start` and `decide.first_start` ask `command_for` for the argv of the model.

The rights are the ones of a ralphex agent, never wider (open question 17): for Claude only the
permission flags of the effective `claude_args` (`claude_rights`), for Codex `--sandbox <work>` of
`capabilities.sandbox_modes`. A read-only Codex sandbox cannot write the result: the start fails
with the reason class `sandbox`. Both hosts get `--add-dir <decision folder>/out`: with narrow
rights only that folder, so the model cannot write `decision.json` or `job.md`. Wide rights
(skipped permissions, a sandbox with full access) do not give this guard.

Layer: below `decide`. It imports neither `decide` nor `sessions`.
"""
import re

from . import capabilities, decidejob, docsconfig, gate, hostenv, routing
from .timing import load_policy

SKIP_FLAG = '--dangerously-skip-permissions'
SKIP_RE = re.compile(r'(?<!\S)--dangerously-skip-permissions(?!\S)')
MODE_RE = re.compile(r'''(?<!\S)--permission-mode(?:=|\s+)(["']?)([A-Za-z]+)\1(?!\S)''')


def claude_rights(claude_args):
    """The permission flags of an effective claude_args: `--dangerously-skip-permissions` and
    `--permission-mode <value>`, nothing else. The `--doc` values of agrouter's part (before
    ' -- ') never count; a value with no separator is read whole."""
    head, tail = docsconfig.router_split(claude_args)
    text = f'{docsconfig.DOC_ARG_RE.sub(" ", head)} {tail or ""}'
    rights = [SKIP_FLAG] if SKIP_RE.search(text) else []
    modes = MODE_RE.findall(text)
    return rights + (['--permission-mode', modes[-1][1]] if modes else [])


def find_program(name, repo):
    """The file of name on the PATH of a clean environment, or None (`routing.find_program`)."""
    return routing.find_program(name, repo)


def executor_of(workdir):
    """The executor that the next start in workdir uses (the same read as `command_for`)."""
    return gate.effective_config(workdir, ()).get('executor') or 'claude'


def command_for(workdir, job_path, result_dir, route=None):
    """(command keys of the session, None) or (None, reason class) for a model in workdir.

    The prompt goes before `--add-dir`: `claude --add-dir` takes a list and would read a later
    prompt as a folder. For Codex the options end with `--` and the prompt comes last.

    route (`decideroute.route_start`) adds the flags of its model and effort (`hostenv.model_args`),
    after the rights. A route of another host adds nothing: the host decides.
    """
    cfg = gate.effective_config(workdir, ())
    executor = cfg.get('executor') or 'claude'
    headless = hostenv.headless_of(executor)
    program = find_program(headless[0], workdir) if headless else None
    if not program:
        return None, 'no-cli'
    prompt = decidejob.prompt_for(job_path)
    routed = route and route.get('host') == executor
    flags = hostenv.model_args(executor, route.get('model'), route.get('effort')) if routed else []
    if executor == 'codex':
        work = capabilities.sandbox_modes(cfg)[1]
        if work is None:  # read-only: the model cannot write result.json
            return None, 'sandbox'
        rights = ['--sandbox', work]
        argv = [program, *headless[1:], *rights, '--add-dir', str(result_dir), *flags, '--',
                prompt]
    else:
        rights = claude_rights(cfg.get('claude_args'))
        argv = [program, *headless[1:], prompt, *rights, '--add-dir', str(result_dir), *flags]
    return {'argv': argv, 'cli_args': rights, 'executor': executor,
            'runner_command': headless[0], 'policy': load_policy()}, None

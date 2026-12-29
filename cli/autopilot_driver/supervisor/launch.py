"""The command and the folder of the next attempt, also for a worktree run that goes on."""
from pathlib import Path

from .. import common, creation
from ..common import log_decision
from ..flows import FlowError
from ..ini import cli_config_paths, is_true, runner_settings
from ..place import plan_branch


class ResumeBlocked(Exception):
    """Restarting this worktree run would lose its progress."""


def add_run_worktree(meta, repo, branch, wt):
    """Make the worktree wt of the run branch again, with its creation record in the flow. The
    runner made the branch, so a new entry says `reused` for it."""
    common.run_quiet(['git', 'worktree', 'prune'], cwd=repo)
    step = meta.get('step')
    record = creation.Record(meta.get('flow'), repo, branch,
                             creation.STORY if step else creation.RUN, step)
    try:
        with record.adding(wt, new=False):
            code, out = common.run_quiet(['git', 'worktree', 'add', str(wt), branch], cwd=repo,
                                         timeout=60)
            if code != 0:
                raise ResumeBlocked(f'cannot check out {branch} in {wt}: {out}')
    except (FlowError, OSError) as exc:  # OSError: also a flow lock that another command holds
        raise ResumeBlocked(f'cannot record the worktree {wt} of {branch}: {exc}') from exc


class LaunchMixin:
    """Choose how the runner starts, so a restart keeps the progress of a worktree run."""

    def worktree_mode(self):
        argv = self.meta['argv']
        if '--worktree' in argv:
            return 'flag'
        cfg = runner_settings(cli_config_paths(self.meta['repo']))
        return 'config' if is_true(cfg.get('use_worktree')) else None

    def run_branch(self):
        """The branch the runner uses for this plan (--branch, or the plan name sans date)."""
        return plan_branch(self.meta)

    def launch(self):
        """(cwd, argv) for the next attempt.

        A worktree run that already has its branch must not start with --worktree again: the
        runner would copy the source checkout's plan (unchecked, when it was never committed
        there) over the branch's ticked plan and redo finished tasks. Such a run continues
        inside the branch's worktree without --worktree; the runner then works on the
        checked-out branch and reads its plan with the progress kept.
        """
        repo, argv = self.meta['repo'], list(self.meta['argv'])
        mode = self.meta.get('kind') == 'run' and self.worktree_mode()
        if not mode:
            return repo, argv
        branch = self.run_branch()
        target = Path(self.meta['target'])
        try:
            rel = (target if not target.is_absolute()
                   else target.resolve().relative_to(Path(repo).resolve())).as_posix()
        except ValueError:
            return repo, argv
        if common.run_quiet(['git', 'rev-parse', '--verify', '-q', f'refs/heads/{branch}'], cwd=repo)[0] != 0 \
                or common.run_quiet(['git', 'cat-file', '-e', f'{branch}:{rel}'], cwd=repo)[0] != 0:
            return repo, argv  # first start: the runner creates the branch and commits the plan
        wt = Path(repo) / '.ralphex' / 'worktrees' / branch
        if not wt.is_dir():
            add_run_worktree(self.meta, repo, branch, wt)
        paths = [cli_config_paths(None)[0], wt / '.ralphex/config']
        if mode == 'config' or is_true(runner_settings(paths).get('use_worktree')):
            raise ResumeBlocked(
                f'use_worktree = true would make the runner copy the unticked plan over the '
                f'progress on {branch}; set use_worktree = false (or remove it) and start the run '
                f'again with -- --worktree, which autopilot resumes in {wt}')
        result, skip = [], False
        for arg in argv:
            if skip:
                skip = False
            elif arg == '--branch':
                skip = True
            elif arg == '--worktree' or arg.startswith('--branch='):
                continue
            else:
                result.append(rel if arg == self.meta['target'] else arg)
        if not self.state.get('resumed_in'):
            self.state['resumed_in'] = str(wt)
            log_decision(self.sdir, kind='recovery', by='autopilot',
                         text=f'continued the run on branch {branch} in {wt} without --worktree',
                         reason='the branch already holds the ticked plan; --worktree would '
                                'replace it with the unticked source plan')
        return str(wt), result

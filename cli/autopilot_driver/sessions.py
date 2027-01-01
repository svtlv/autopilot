"""Sessions: discovery (list), shims, tool checks and the session launch. The start of the
supervisor is in sessionlaunch, the plan and plan-review commands are in plancmd, and the run
command is in runcmd."""
import hashlib
import os
import secrets
import shlex
import shutil
import sys
import time
from pathlib import Path

from . import (
    account, busshim, common, conductrec, decidelaunch, gate, guard, hostenv, launchlog,
    resumematch, retry, uncommitted)
from .common import (
    die, emit, log_decision, now, read_dict, read_json, ROUTER, SCRIPT,
    session_active, state_root, write_json)
from .findcli import find_cli
from .timing import load_policy
from .capabilities import (
    base_command, codex_fallback_args, codex_fallback_blocker, review_capability,
    runner_has_design, runner_has_plan_review, sandbox_advice)
from .events import DESIGN_MODES
from .ini import redact
from .worktree import dirty_snapshot
from .wake import host_session_id, own_tab
from .layout import ensure_chat_rules, ensure_safety_rules, lacks_safety_rules, repo_relative
from .flows import FlowError, launch_problem, load_flow, session_owner
from .gitlock import story_launch
from .sessionlaunch import launch_supervisor, register_lock


def in_repo(meta, repo):
    """A session belongs to its folder and, for a run in a new worktree, to the source checkout."""
    return repo in (meta.get('repo'), meta.get('source_repo'))


ENDED = ('done', 'failed', 'stopped')  # the statuses of a session that ended
NO_REVIEW = '--external-review-tool=none'  # the runner flag that skips the external code review
REVIEW_ONLY = '--review'  # the runner flag that skips the tasks and keeps the plan in place
SKIPPED_REVIEW = 'skipped the external code review for this run'
RUNNER_SHIMS = ('fzf', 'autopilot-editor')  # the shims that the runner itself starts


def session_lost(st):
    """The supervisor of this state.json died before the session ended (its pid is gone, or
    belongs to another process now). A session that no supervisor registered is not lost."""
    return bool(st.get('pid')) and st.get('status') not in ENDED \
        and common.owner_gone(st['pid'], st.get('pid_token'))


def read_state(sdir):
    """The state.json of the session folder sdir: {} for a session with no record, None when nobody
    knows the state. `start_session` writes state.json before session.json, so a session.json with no
    state is no end of the session. A lost file comes back from the state mirror first."""
    path = sdir / 'state.json'
    st = read_json(path, {})
    if not (isinstance(st, dict) and st):
        common.on_missing(sdir)  # a lost state folder
        common.on_lost(path)  # or only this file
        st = read_json(path, {})
    if isinstance(st, dict) and st:
        return st
    return None if path.exists() or (sdir / 'session.json').exists() else {}


def prompt_unknown(st):
    """True when the state st cannot say which prompt waits: its `waiting` is no object, or its
    status is `waiting` and it names no prompt id. Such a state shows no closed prompt."""
    waiting = st.get('waiting') or {}
    return not isinstance(waiting, dict) \
        or st.get('status') == 'waiting' and waiting.get('id') is None


def list_sessions(repo=None, all_repos=False):
    root = state_root() / 'sessions'
    out = []
    if not root.exists():
        return out
    for d in sorted(root.iterdir(), reverse=True):
        meta = read_dict(d / 'session.json')
        if not meta or (not all_repos and repo and not in_repo(meta, repo)):
            continue
        st = read_json(d / 'state.json', {})
        out.append({'session': d.name, 'kind': meta['kind'], 'target': meta.get('target'),
                    'status': st.get('status'), 'alive': session_active(st),
                    'created': meta.get('created_iso'),
                    **({'mode': meta['mode']} if meta.get('mode') else {})})
    return out


def cmd_list(args):
    emit({'sessions': list_sessions(common.git_root(), args.all)[:20]})


def standalone_sessions(flow, repo):
    """The session.json of each session of this repository that records the flow id."""
    root = state_root() / 'sessions'
    if not flow or not root.is_dir():
        return []
    metas = (read_json(d / 'session.json') for d in root.iterdir())
    return [m for m in metas
            if isinstance(m, dict) and m.get('flow') == flow and in_repo(m, repo)]


def flow_exists(flow, repo):
    """A flow with flow.json, or a standalone flow: a session.json of this repository records
    the id that the driver made, and a later command passes it on."""
    return load_flow(flow) is not None or bool(standalone_sessions(flow, repo))


def path_mark(flow, repo, source=None):
    """True when a new session gets the PATH rule of new work (launch_env).

    A resume takes the mark of its source session. A session of a flow takes the mark of its
    flow.json, and of a standalone flow the mark of its newest session. A new session with no
    flow has the mark. A flow or session of an older version has none, so its PATH stays.
    """
    if source:
        marked = read_json(state_root() / 'sessions' / source / 'session.json', {}) or {}
    else:
        marked = load_flow(flow)
        if marked is None:
            found = standalone_sessions(flow, repo)
            if not found:
                return True
            marked = max(found, key=lambda m: m.get('created') or 0)
    return marked.get('path_rule') is True


def require_setup(flow, cli_args):
    """The setup gate (gate.require_ready) of plan, plan-review and run with no existing flow.
    Outside a repository the launch refuses anyway."""
    repo = common.git_root()
    if repo and not flow_exists(flow, repo):
        gate.require_ready(repo, cli_args)


def shim_files(outbox=None):
    """The names of the files that `write_shims` makes."""
    suffix = '.cmd' if common.WINDOWS else ''
    return [name + suffix for name in RUNNER_SHIMS] + (busshim.file_names() if outbox else [])


def write_shims(sdir, bindir, outbox=None):
    """The fzf and editor shims of a runner, in bindir. Each one holds the session folder in
    its own text, so the runner environment never names it. outbox: the outbox folder of the run, for
    the command `autopilot-bus` of its agents. That shim holds this folder and no session path."""
    bindir = common.make_dirs(bindir)
    py, me = sys.executable, str(SCRIPT)
    if outbox:
        call = [py, '-X', 'utf8', me, '_shim', busshim.NAME, str(outbox)]
        for name, text in busshim.shims(call).items():
            common.write_text_atomic(bindir / name, text)
            (bindir / name).chmod(0o755)
    for name in RUNNER_SHIMS:
        if common.WINDOWS:
            common.write_text_atomic(bindir / f'{name}.cmd',
                                     f'@echo off\r\n@"{py}" -X utf8 "{me}" _shim {name} '
                                     f'"{str(sdir).replace("%", "%%")}" %*\r\n'
                                     'exit /b %ERRORLEVEL%\r\n')
        else:
            path = bindir / name
            common.write_text_atomic(path, f'#!/bin/sh\nexec "{py}" "{me}" _shim {name} '
                                           f'{shlex.quote(str(sdir))} "$@"\n')
            path.chmod(0o755)
    return bindir


def require_tools(cli_args=()):
    """Stop before anything starts when the runner, or a router that is needed, is missing."""
    cli = find_cli()
    missing = [] if cli else ['ralphex.windows']
    # AUTOPILOT_NO_ROUTER=1 skips the router check (tests with a fake runner)
    if not shutil.which(ROUTER) and not os.environ.get('AUTOPILOT_NO_ROUTER'):
        repo = common.git_root()
        if gate.router_needed(repo, gate.effective_config(repo, cli_args)):
            missing.append(ROUTER)
    if missing:
        die(f"not installed: {', '.join(missing)}; {common.SETUP_HINT}")
    return cli


def start_session(kind, target, cli_args, max_restarts, flow=None, extra=None, prompt=None,
                  report=True, sid=None):
    """Start a supervised runner session; prompt replaces target in the runner argv only.

    Returns the start result; report=False leaves the output to the caller. Every runner
    launch comes here, so a flow in triage or a stopped flow is refused here. A story run
    waits for a running design merge of its flow, and a merged story is refused. sid: the
    session id that a journal reserved (launch_reserved).
    """
    refuse_launch(flow)
    step = (extra or {}).get('step') if kind == 'run' else None
    try:
        with story_launch(flow, step):
            result = launch_session(kind, target, cli_args, max_restarts, flow, extra, prompt,
                                    sid)
    except common.LockTimeout as exc:
        if sid:  # a busy lock is no refusal: the journal of the caller stays open
            raise
        die(str(exc))
    except FlowError as exc:
        die(str(exc))
    if report:
        emit(result)
    return result


def new_session_id(kind):
    return f"{time.strftime('%Y%m%d-%H%M%S')}-{kind}-{secrets.token_hex(2)}"


def launch_reserved(sid, kind, target, cli_args, max_restarts, flow=None, extra=None,
                    prompt=None):
    """Start the session that a journal reserved as sid, once (no output).

    A journal step stores sid before the launch, so a rerun after a kill starts no second
    runner: launched(sid) finds a registered supervisor, and a session.json with no registered
    supervisor (an incomplete launch) gets only its supervisor. A busy lock raises LockTimeout.
    """
    return start_session(kind, target, cli_args, max_restarts, flow, extra, prompt=prompt,
                         report=False, sid=sid)


def launched(sid):
    """The start result of session sid when its supervisor registered (its pid in state.json),
    else None. The check of a journal launch step: another session, also an older run of the
    same plan, never counts."""
    sdir = state_root() / 'sessions' / sid
    meta = read_json(sdir / 'session.json')
    st = read_json(sdir / 'state.json', {}) or {}
    return session_result(sdir, meta, st) if meta and st.get('pid') else None


def session_result(sdir, meta, st, method=None):
    """The start result of a session, from its session.json and state.json."""
    return {'session': Path(sdir).name, 'flow': meta['flow'], 'state_dir': str(sdir),
            'supervisor_pid': st.get('pid'),
            'launch_method': method or (meta.get('launch') or {}).get('method'),
            'command': ' '.join(meta['argv']),
            'executor': meta.get('executor'),
            'executor_fallback_reason': meta.get('executor_fallback_reason'),
            **({'mode': meta['mode']} if meta.get('mode') else {}),
            **({'plan_review': meta.get('plan_review')} if meta.get('kind') == 'plan' else {})}


def finish_launch(sdir, meta, flow):
    """A reserved session with session.json and no registered supervisor: a launch that a kill
    stopped. Start only its supervisor; never make a second session.

    The supervisor of the killed launch may still start (an orphan). Under register_lock it
    either registered already (its result is reported) or it finds the one started here and
    exits with no write; the result names the registered supervisor.
    """
    with register_lock(sdir):
        st = read_json(sdir / 'state.json', {}) or {}
        if not st.get('pid'):
            st = {k: v for k, v in st.items() if k != 'last_error'}
            st.update(status='starting', seq=st.get('seq') or 0, events=st.get('events') or [])
            write_json(sdir / 'state.json', st)
            meta = tasks_of_now(sdir, meta)
    if not st.get('pid'):
        launch_supervisor(sdir, meta['repo'], flow)
        st = read_json(sdir / 'state.json', {}) or {}
        meta = read_json(sdir / 'session.json', meta)  # the supervisor wrote how it started
    return session_result(sdir, meta, st)


def tasks_of_now(sdir, meta):
    """meta of a session that has no supervisor yet, with the flags for its plan of now
    (`tasks_again`): the plan can have got tasks after the kill that stopped the launch."""
    runner, *rest = meta.get('argv') or ['']
    rest, cli_args, changed = tasks_again(meta, rest, list(meta.get('cli_args') or []),
                                          meta.get('repo'))
    if not changed:
        return meta
    meta = dict(meta, argv=[runner, *rest], cli_args=cli_args)
    write_json(sdir / 'session.json', meta)
    for text, reason in changed:
        log_decision(sdir, kind='recovery', by='autopilot', text=text, reason=reason)
    return meta


def new_command(cli, kind, target, cli_args, repo, prompt, mode, existing=False):
    """(session.json keys, decisions to log) of a new session: the runner argv with the flags
    that autopilot adds, and the executor that is usable now (none ends the command). A login
    that the driver cannot check never ends it. existing: a session of an existing flow, which
    a failed Codex sandbox never stops. A decision is (text, reason[, kind])."""
    effective = gate.effective_config(repo, cli_args)
    executor = effective.get('executor') or 'claude'
    capabilities = review_capability(repo, dict(effective, executor=executor), existing)
    execution = capabilities['execution']
    codex = capabilities['codex_executor']  # Codex as the one that does the work
    fallback, decisions = {}, []
    if not execution['usable']:
        blocker = codex_fallback_blocker(repo, effective, cli_args) \
            if execution['fallback'] else None
        if execution['fallback'] and not blocker:
            cli_args = codex_fallback_args(cli_args, runner_has_design(cli) is not False)
            executor, fallback = 'codex', {'executor_fallback_reason': execution['reason']}
            decisions.append(('switched this session to the Codex executor; phase models reset '
                              'to routing', execution['reason']))
        elif execution['state'] is None:
            decisions.append((f'started the {executor} executor with a login that is not checked',
                              execution['reason'], 'note'))
        elif blocker:
            die(f"{execution['reason']}; {blocker}")
        elif 'fix' in codex:  # the sandbox check failed
            other = '' if executor == 'codex' else f"; Codex cannot take over: {codex['reason']}"
            die(f"{execution['reason']}{other}; {sandbox_advice(codex)}")
        else:
            die(f"{execution['reason']}; log in, or run `autopilot setup-check`, before starting")
    if executor == 'codex' and codex.get('sandbox'):
        failed = codex['sandbox']
        decisions.append(('started the Codex executor although its sandbox check failed',
                          f"{failed['reason']}; {sandbox_advice(failed)}", 'note'))
    argv = [cli, '--no-color']
    if kind == 'plan':
        argv += {'review': ['--plan-review', target], 'design-review': ['--design-review', target],
                 'design': ['--design', prompt or target]}.get(mode, ['--plan', prompt or target])
    else:
        argv += [target]
    if not any(a == '--wait' or a.startswith('--wait=') for a in cli_args) \
            and not effective.get('wait_on_limit'):
        # without it the runner exits on a limit and the whole run restarts;
        # with it the runner retries the same step in place
        argv.append(f"--wait={int(os.environ.get('AUTOPILOT_LIMIT_WAIT', 900))}s")
        decisions.append((f'added {argv[-1]}', 'wait_on_limit is not set: let the runner wait on '
                          'rate limits and retry the same step instead of exiting'))
    why = skipped_review(capabilities, kind, executor, cli_args)
    if why:
        argv.append(NO_REVIEW)
        decisions.append((SKIPPED_REVIEW, why))
    return {'argv': argv + cli_args, 'cli_args': list(cli_args), 'executor': executor,
            'policy': load_policy(), **fallback}, decisions


def skipped_review(capabilities, kind, executor, cli_args):
    """Why a run gets `NO_REVIEW`, or None: Claude does the work of a run, the user gave no
    reviewer flag, and the Codex that would review it cannot run."""
    if kind != 'run' or executor != 'claude' \
            or any(a.startswith('--external-review-tool') for a in cli_args):
        return None
    code_review = capabilities['code_review']
    return code_review['reason'] \
        if code_review['tool'] == 'codex' and not code_review['usable'] else None


def halted_source(source, info):
    """True when a stop or a pause of the flow of info (flow.json) ended the session source: its
    `halt.sessions`, or the mark of a resume that is not complete."""
    return source in (info.get('resuming') or ()) \
        or source in ((info.get('halt') or {}).get('sessions') or ())


def limit_run(info, source):
    """True when source is the run that the rule `skip-review` of its story started again (the
    conductor of an older CLI), or a resume of it: its flags hold `NO_REVIEW` that the driver
    added."""
    rec, metas = conductrec.read(info['flow']) or {}, guard.session_metas()
    return any(source in guard.chain(story['limit_rule'], metas)
               for story in (rec.get('stories') or {}).values()
               if isinstance(story, dict) and story.get('limit_rule'))


def reviewer_of_now(source, old, rest, cli_args, repo):
    """(runner arguments, flags, decisions) of the resume of a session that a stop or a pause
    ended. A changed setting applies now: each `NO_REVIEW` that the driver added goes, and the rule
    of a new run (`new_command`) applies with the configs of now. A flag of the user stays."""
    info = load_flow(old.get('flow')) if old.get('flow') else None
    if old.get('kind') != 'run' or not info or not halted_source(source, info):
        return rest, cli_args, []
    had = NO_REVIEW in rest
    if NO_REVIEW in cli_args and NO_REVIEW not in (info.get('cli_args') or ()) \
            and limit_run(info, source):
        cli_args = [a for a in cli_args if a != NO_REVIEW]
    if NO_REVIEW not in cli_args:
        rest = [a for a in rest if a != NO_REVIEW]
    effective = gate.effective_config(repo, cli_args)
    executor = effective.get('executor') or 'claude'
    why = skipped_review(review_capability(repo, dict(effective, executor=executor), True), 'run',
                         executor, cli_args)
    if not why:
        return rest, cli_args, [('dropped the flag that skipped the external code review',
                                 'the settings of now apply to the resumed run')] \
            if had and NO_REVIEW not in rest else []
    at = len(rest) - len(cli_args) if cli_args and rest[-len(cli_args):] == cli_args else len(rest)
    return [*rest[:at], NO_REVIEW, *rest[at:]], cli_args, [] if had else [(SKIPPED_REVIEW, why)]


def tasks_again(old, rest, cli_args, repo):
    """(runner arguments, flags, decisions) of a resume of the run session with the meta old. The
    `REVIEW_ONLY` that the conductor added to the run of a rebuilt story goes when the plan has
    open tasks again (a change request): with the flag, no runner does them."""
    same = rest, cli_args, []
    if old.get('kind') != 'run' or not old.get('flow') or old.get('step') is None \
            or REVIEW_ONLY not in rest:
        return same
    if not conductrec.story(conductrec.read(old['flow']), str(old['step']))['review_only']:
        return same
    # the plan can have its other date form now, as for a change request (`changerun.work_of`)
    paths = uncommitted.with_other_date(Path(repo) / old['target'])
    try:
        text = next(p for p in paths if p.is_file()).read_text(encoding='utf-8', errors='replace')
    except (OSError, StopIteration):
        return same
    if not uncommitted.open_boxes(text):
        return same
    return ([a for a in rest if a != REVIEW_ONLY], [a for a in cli_args if a != REVIEW_ONLY],
            [(f'dropped the flag {REVIEW_ONLY}',
              'the plan has open tasks now, so this run does them')])


def runner_of(repo, argv):
    """(executor, file name of its command) that this runner argv starts with the configs of
    now. session.json records both, and a later start compares them."""
    cfg = gate.effective_config(repo, argv[1:])
    executor = cfg.get('executor') or 'claude'
    key = f'{executor}_command'
    # redact first: a secret argument with a slash would stay in the file name
    return executor, base_command(redact(key, cfg.get(key))) or executor


def resumed_command(source, cli, repo):
    """(session.json keys, decisions to log) of a session that resumes session source: the same
    runner argv (also after an executor fallback) and policy, with no new choice. It ends the
    command when source has no runner command in this state folder. launch_session records the
    executor that this argv starts with the configs of now. A session that a stop or a pause
    ended gets the reviewer of now (`reviewer_of_now`)."""
    old = read_json(state_root() / 'sessions' / source / 'session.json')
    if not isinstance(old, dict) or not old.get('argv'):
        die(f'cannot resume {source}: the state folder {state_root()} has no runner command of it')
    runner, *rest = old['argv']
    decisions = []
    if not (os.path.exists(runner) or shutil.which(runner)):  # an upgrade of the runner moved it
        decisions.append((f'started the runner {cli}', f'the runner {runner} of {source} is gone'))
        runner = cli
    reason = old.get('executor_fallback_reason')
    rest, cli_args, changed = reviewer_of_now(source, old, rest,
                                              list(old.get('cli_args') or []), repo)
    decisions += changed
    rest, cli_args, changed = tasks_again(old, rest, cli_args, repo)
    decisions += changed
    return {'argv': [runner, *rest], 'cli_args': cli_args,
            'policy': old.get('policy') or load_policy(),
            **({'executor_fallback_reason': reason} if reason else {})}, decisions


def ralphex_command(cli, kind, target, cli_args, repo, prompt, mode, flow, source):
    """(session.json keys, decisions to log) of a ralphex runner session: the argv of source for
    a resume, else a new one, with the executor that it starts with the configs of now."""
    command, decisions = resumed_command(source, cli, repo) if source else new_command(
        cli, kind, target, cli_args, repo, prompt, mode, flow_exists(flow, repo))
    # a resume keeps the argv, so a changed config can still change what the runner starts
    command['executor'], command['runner_command'] = runner_of(repo, command['argv'])
    decisions += resumematch.start_decisions(list_sessions(repo), kind, repo, target, command,
                                             source, mode)
    return command, decisions


def launch_session(kind, target, cli_args, max_restarts, flow, extra, prompt, sid=None):
    """The checks, the session folder and the supervisor of start_session.

    session.json is the last file of the folder, written before the supervisor starts: a
    folder without it is a launch that a kill stopped early, and nothing reads it. With
    restore_from in extra (a resume), the runner command is the one of that session. A session
    of kind decide or report (decidelaunch) starts one model and no ralphex runner.
    """
    chosen = decidelaunch.command(kind, extra, cli_args)  # one model: no ralphex runner
    extra = decidelaunch.prepare(extra) if chosen else extra
    cli = None if chosen else require_tools(cli_args)
    repo = common.git_root()
    if not repo:
        die('not inside a git repository')
    if Path.cwd().resolve() != Path(repo):
        die(f'run from the repository root: {repo}')
    if sid:
        sdir = state_root() / 'sessions' / sid
        meta = read_json(sdir / 'session.json')
        if meta:
            return finish_launch(sdir, meta, flow)
    mode = (extra or {}).get('mode')
    review_only, design = mode == 'review', mode in DESIGN_MODES
    if design and runner_has_design(cli) is False:
        die(f'{Path(cli).name} has no --design (v1.7.0-windows.7+): '
            'upgrade it with `autopilot tools`')
    key = (lambda t: resumematch.target_key(repo, t)) if mode == 'design-review' else str
    for s in list_sessions(repo):
        if s['alive'] and s['kind'] == kind and s.get('mode') == mode \
                and key(s['target']) == key(target):
            die(f"session already active for this target: {s['session']}")
    source = (extra or {}).get('restore_from')
    command, decisions = chosen or ralphex_command(cli, kind, target, cli_args, repo, prompt,
                                                   mode, flow, source)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    reserved, sid = bool(sid), sid or new_session_id(kind)
    sdir = state_root() / 'sessions' / sid
    if reserved and sdir.exists():  # the half-made folder of a killed launch: no session.json
        common.on_removed(sdir)
        shutil.rmtree(sdir)
    common.make_dirs(sdir / 'inbox')
    review_native = runner_has_plan_review(cli) if kind == 'plan' and not design else None
    if review_only and review_native is False:
        die(f"{Path(cli).name} has no --plan-review (it needs v1.7.0-windows.4 or newer): "
            'upgrade it with `autopilot tools`')
    # also a resume: a plan of an earlier run gets the safety rules now
    if kind == 'run':
        plan, root = Path(repo) / target, repo if (extra or {}).get('step') is not None else None
        if source and resumematch.note_rules(source, lacks_safety_rules(plan)):
            decisions.append(resumematch.RULES_DECISION)
        try:  # a story run stays in its worktree: a saved path may have changed to a link
            ensure_safety_rules(plan, root)
            # a new run only: the runner continues an earlier run only with the same plan
            if not source and not resumematch.session_before(list_sessions(repo), kind, repo, target,
                                                             mode):
                ensure_chat_rules(plan, root)
        except ValueError:
            die(f'the plan {target} is not inside the worktree {repo}')
    _, start_branch = common.run_quiet(['git', 'branch', '--show-current'], cwd=repo)
    # the files that had changes before this flow: a move to a new worktree leaves them here
    baseline = None if flow else dirty_snapshot(repo)
    # a session of a flow with flow.json belongs to the flow's owner chat and tab (the
    # orchestrator), not to the worker that starts it
    owner, tab = session_owner(flow)
    chat, chat_tab = host_session_id(), own_tab()
    if source and not chat:  # no chat resumes it: it stays with the chat of its source
        old = read_json(state_root() / 'sessions' / source / 'session.json', {}) or {}
        chat, chat_tab = old.get('owner'), old.get('tab')
    # the account that a resume passes, else the one of this environment: read once, and the
    # supervisor and its runner run under it (start_job)
    record = (extra or {}).get('account') or account.current()
    # a flow with flow.json: the worker (or the inline loop) sends the critical prompts of its
    # session with `question add`, so they wait for the question queue, with a safety deadline
    queued = load_flow(flow) is not None
    # the plan of a plan review; never the epic of a design session (the guard reads plan_file)
    write_json(sdir / 'state.json', {'status': 'starting', 'seq': 0, 'events': [],
                                     **({'plan_file': target} if review_only else {}),
                                     **({'epic_file': repo_relative(repo, target)}
                                        if mode == 'design-review' else {})})
    wt = (extra or {}).get('worktree') or {}
    launchlog.write(sdir, kind, cli, review_native, decisions, record, wt)
    meta = {
        'start_branch': start_branch or None,
        'kind': kind, 'target': target, 'repo': repo, **command,
        'owner': owner or chat, 'tab': tab or chat_tab, 'account': record,
        'login_vars': hostenv.login_vars(), 'login_marks': hostenv.login_marks(),
        # no `--max-restarts`: the supervisor reads `<retry_step>_retries` at each check
        **({'retry_step': 'run' if kind == 'run' else 'design' if design else 'plan'}
           if max_restarts is None else {'max_restarts': max_restarts}),
        'limits_repo': retry.repo_of(flow, {**(extra or {}), 'repo': repo}), 'created': now(),
        'flow': flow or f'flow-{stamp}-{secrets.token_hex(2)}',
        'created_iso': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'repo_hash': hashlib.sha1(repo.encode()).hexdigest()[:8], 'plan_review': review_native,
        'path_rule': path_mark(flow, repo, source),  # extra wins: the mark of an open journal
        **({'baseline': baseline} if baseline is not None else {}),
        **({'queue_prompts': True} if queued else {}), **(extra or {})}
    guard.start(sdir, meta)
    # the last file of the folder: from here a rerun of a journal only starts the supervisor
    write_json(sdir / 'session.json', meta)
    job = launch_supervisor(sdir, repo, flow)
    # no job: the conductor finished this launch first (`conductheal.launched`)
    st, method = ({'pid': job.pid}, job.method) if job else (read_state(sdir) or {}, None)
    return session_result(sdir, read_json(sdir / 'session.json'), st, method)


def refuse_launch(flow):
    """End the command when the flow starts no runner now (pending or stopping/stopped)."""
    problem = launch_problem(flow)
    if problem:
        die(problem)


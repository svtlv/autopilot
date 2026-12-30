"""Push the run branch and open its pull or merge request (publish)."""
import contextlib
import os
import re
from pathlib import Path

from . import common, creation, flowclean, guard, hostenv, journal, prhost, simplestory
from .common import die, emit, log_decision, read_json, session_dir
from .readiness import branch_tip, draft_reasons
from .worktree import branch_owner, porcelain_paths, without_runner
from .place import default_branch, pr_title, run_work
from .backlog import publish_backlog, same_path
from .flowdone import close_run
from .flows import FlowError, STOP_STATES, edit_flow, load_flow, record_step, step_id
from .gitlock import git_guard, git_lock, publish_lock
from .publishrecord import (
    intend_simple, other_final_request, prove_simple, record_no_request, record_simple,
    simple_flow)
from .remotes import git_remote, remote_read, remote_sha
from .steps import owner_problem

# the result line that record() of push_run logs
RESULT_RE = re.compile(r'(Opened (draft )?|Updated )pull request|Pushed |Did not publish')
PUBLISH_STEPS = ('backlog', 'prepare', 'push', 'record-push', 'pull-request', 'record')
NOT_ENDED = 'the run of the flow did not end'  # why the request of a failed run is a draft
NO_PR = ('pr', 'pr_skipped')  # the story fields that a publish with no request removes
NO_TOOL = 'no-tool'  # the story field `pr_skipped`: no request tool for the host (no gh or glab)


def ended_publish(sdir):
    """What the last publish of a done run with no story gave, from the log of its session: {'pr',
    'pushed', 'skipped'}. None when there was none, or when the user must repeat it. Only a
    publish with a request is in flow.json too (`record_simple`)."""
    found = [d for d in common.read_jsonl(Path(sdir) / 'decisions.jsonl')
             if d.get('by') == 'autopilot' and RESULT_RE.match(d.get('text') or '')]
    return found[-1].get('published') if found else None


def story_target(meta, args):
    """(flow, step id, step, epic branch) of a story run, or None for a run without a step.

    A run session of a story (its `step` in session.json) or `--step` makes publish a story
    publish: the base is the recorded integration branch, never another branch.
    """
    sid = step_id(getattr(args, 'step', None))
    if meta.get('step') is not None:
        if sid is not None and sid != step_id(meta['step']):
            die(f"the session belongs to story {meta['step']}, not to story {sid}")
        sid = step_id(meta['step'])
    if sid is None:
        return None
    flow = meta.get('flow')
    info = load_flow(flow)
    if info is None:
        die(f'flow {flow} has no flow.json: a story publish needs the flow of its design')
    step = (info.get('steps') or {}).get(sid)
    if step is None:
        die(f'flow {flow} has no story {sid}')
    if step.get('state') == 'done':
        die(f'story {sid} is done (merged): nothing more to publish; put new work into another '
            'story or a new flow')
    epic = (info.get('epic') or {}).get('branch')
    if not epic:
        die(f'flow {flow} has no integration branch: run design start first')
    why = owner_problem(info)
    if why:
        die(why)
    if branch_owner(info['repo'], epic) != flow:
        die(f'the branch {epic} is not the one that flow {flow} made (it was deleted, or made '
            'again): start a new flow for the remaining work')
    if args.base and args.base != epic:
        die(f'story {sid} goes into the integration branch {epic}, not into {args.base}')
    if (args.mode or 'pr') != 'pr':
        die(f'story {sid} needs a pull request into {epic}: design merge merges only a '
            'published story, so --mode push or off is for a single plan only')
    return flow, sid, step, epic


def cmd_publish(args):
    """publish RUN_SESSION."""
    publish_run(args)


def publish_run(args):
    """Push the run's branch and open (or reuse) a pull request against its base branch.

    The operation lock comes first: flows/<flow>/ops/publish-<sid>.lock for a story (then its
    story publish lock), sessions/<id>/ops/publish.lock for a single run. A story publish gets
    its publish lock and checks the owner of the branches under git_lock (a takeover holds it).

    A run with no story ends in the final request of its flow: the merged work of the flow goes before
    it, with no lock held (`flowclean.tidy`). The branch of this publish stays.
    """
    sdir = session_dir(args.session)
    meta = read_json(sdir / 'session.json', {}) or {}
    st = read_json(sdir / 'state.json', {}) or {}
    if meta.get('kind') != 'run':
        die('publish takes a run session')
    story = story_target(meta, args)
    if not story:
        flowclean.tidy(meta.get('flow'), keep=run_work(meta)[0])
    ops = journal.ops_dir(flow=story[0]) if story else journal.ops_dir(sdir=sdir)
    try:
        with journal.op_lock(ops, 'publish', story[1] if story else None):
            if not story:
                return push_run(args, sdir, meta, st, None, ops)
            with contextlib.ExitStack() as held:
                with git_lock(story[0]):
                    held.enter_context(publish_lock(story[0], story[1]))
                    why = owner_problem(load_flow(story[0]) or {})
                if why:
                    die(why)
                st = read_json(sdir / 'state.json', {}) or {}  # again: a merge can end meanwhile
                push_run(args, sdir, meta, st, story_target(meta, args), ops)
    except (common.LockTimeout, journal.JournalError) as exc:  # OrphanRunning of a step
        die(str(exc))


class PushFailed(Exception):
    """git push failed: the publish ends with the reason, and a new run starts again."""


def backlog_commit(folder, branch, before):
    """The backlog commit that a publish made on top of before: the data of its backlog step
    ({'backlog', 'tip'}), or None when the branch has not exactly that one commit more."""
    if not before:
        return None
    code, out = common.run_quiet(['git', 'rev-list', '--parents', f'{before}..refs/heads/{branch}'],
                                 cwd=folder)
    lines = out.splitlines() if code == 0 and out else []
    if len(lines) != 1 or lines[0].split()[1:] != [before]:
        return None
    sha = lines[0].split()[0]
    _, subject = common.run_quiet(['git', 'log', '--no-show-signature', '-1', '--format=%s', sha],
                                  cwd=folder)
    if not (subject or '').startswith('docs(backlog): '):
        return None
    _, files = common.run_quiet(
        ['git', 'show', '--no-show-signature', '--name-only', '--format=', sha], cwd=folder)
    return {'backlog': {'files': sorted((files or '').split('\n')) if files else [],
                        'commit': sha, 'message': subject}, 'tip': sha}


def known_tip(old, folder, branch, tip):
    """True when tip is the branch tip before or after the backlog step of the older run."""
    mark = old.mark('backlog')
    if mark:
        return tip == (mark.get('data') or {}).get('tip')
    return tip == old.data.get('tip') or \
        (backlog_commit(folder, branch, old.data.get('tip')) or {}).get('tip') == tip


def settle_older(sdir, old):
    """reconcile of a publish: log what an older run did before a new run replaces it (the tip
    or the options changed meanwhile). The new run pushes and reuses what is still needed."""
    data = {name: (old.mark(name) or {}).get('data') or {} for name in old.marked}
    pushed = data.get('push', {}).get('sha')
    url = (data.get('pull-request', {}).get('pr') or {}).get('url')
    log_decision(sdir, kind='decision', by='autopilot', op_id=old.op_id, superseded=old.marked,
                 text=(f"A stopped publish of {(old.params or {}).get('branch')} is replaced "
                       f"(done: {', '.join(old.marked)})"
                       + (f'; it pushed {pushed[:12]}' if pushed else '')
                       + (f'; its pull request: {url}' if url else '')),
                 reason='the branch tip, the publish options or the run changed after it stopped')


def log_backlog(sdir, op_id, done, branch):
    """Log the backlog commit of a publish once: a rerun finds the line by its op_id and its
    commit (None when the commit failed)."""
    commit = done.get('commit')
    if any(d.get('op_id') == op_id and 'backlog' in d and d['backlog'] == commit
           for d in common.read_jsonl(sdir / 'decisions.jsonl')):
        return
    log_decision(sdir, kind='decision', by='autopilot', op_id=op_id, backlog=commit,
                 text=(f"committed {len(done['files'])} backlog file(s) on {branch}: "
                       f"{done['message']}") if commit else
                 f"did not commit {len(done['files'])} backlog file(s): {done['error']}",
                 reason='publish commits the backlog files of the flow before the push')


def push_run(args, sdir, meta, st, story, ops):
    """The publish itself: one journaled operation (kind publish, PUBLISH_STEPS) in ops.

    params are the branch, the mode and the base. The branch tip is data: a rerun continues the
    journal when the tip is the one before or after its backlog commit. Another tip, or a story
    journal that recorded another run, makes a new run: settle_older logs the older one.
    """
    if not story and meta.get('flow'):  # what the user chose in the chat: flow publish-choice
        choice = (load_flow(meta['flow']) or {}).get('publish_choice') or {}
        args.mode = args.mode or choice.get('mode')
        args.draft = args.draft or bool(choice.get('draft'))
    mode = args.mode or 'pr'
    branch, folder, base, base_why = run_work(meta)
    info = simple_flow(meta.get('flow')) if not story else None
    start = (info or {}).get('base_branch')  # the branch that the flow started on
    # the run works on another branch than the flow started on: its request goes into that one
    forced = bool(start and branch != start)
    if story:
        base, base_why = story[3], f'the integration branch of the epic (story {story[1]})'
        if story[2].get('branch') and story[2]['branch'] != branch:
            die(f"story {story[1]} works on {story[2]['branch']}, but this run is on {branch}")
        if story[2].get('worktree') and not same_path(story[2]['worktree'], folder):
            folder = story[2]['worktree']
    elif forced:
        if args.base and args.base != start:
            die(f"the final pull request of flow {meta['flow']} goes into {start}, the base branch "
                f'of the flow, not into {args.base}')
        base, base_why = start, 'the base branch of the flow'
    elif args.base:
        base, base_why = args.base, 'chosen with --base'
    out = {'branch': branch, 'folder': folder, 'base': base, 'base_why': base_why,
           'mode': mode, 'pushed': False, 'pr': None, 'skipped': None, 'backlog': None}
    if story:
        out['step'] = story[1]
    j, local, reasons, no_tool = None, None, [], False
    newer = {}  # the cache of `replaced`
    unproved = None  # why the request of a SIMPLE flow has no proof (`prove_simple`)
    by_model = bool(os.environ.get(hostenv.DECISION_ENV))  # a fix model is not the user

    def ends_flow(complete):
        """True for the publish of a done run with no story: it ends its simple flow (flowdone). A
        publish that the user must repeat (complete False), or one with a request that has no
        proof, does not."""
        return complete and not unproved and not story and st.get('status') == 'done' \
            and not replaced()

    def replaced(fresh=False):
        """True when a newer run of the simple flow started after this one: the older run ends
        nothing (its record is no end), and the conductor follows the newer run. The answer is
        cached; fresh looks again (inside the flow lock of the close: a newer session with no
        supervisor yet is no live session)."""
        flow = meta.get('flow')
        if not flow or (newer.get('found') is not None and not fresh):
            return bool(newer.get('found'))
        metas = guard.session_metas()
        oldest = guard.age_key(sdir.name, metas.get(sdir.name))
        newer['found'] = any(
            m.get('flow') == flow and m.get('kind') == 'run' and simplestory.of_story(m, simplestory.SIMPLE_ID)
            and guard.age_key(n, m) > oldest for n, m in metas.items())
        return newer['found']

    def record(skipped, complete):
        """The flow record (again: prepare dropped the request) and the decision line, which
        carries op_id and the result: a rerun, also after the journal is gone, logs no second.
        `published` in the line of a done run tells that its publish ended (`ended_publish`). The
        record of the request of a SIMPLE flow starts with an empty proof, and then the request is
        read once (`prove_simple`): with no proof, no line says that the publish ended."""
        nonlocal unproved
        url = (out['pr'] or {}).get('url')
        draft = bool((out['pr'] or {}).get('draft'))  # the state of the request, not the decision
        if story and out['pushed']:
            # a fix model keeps a closed or merged request on the story: the check of its fix reads
            # `closed` at once, and the story waits for the user
            kept = url or (out.get('request_url') if by_model
                           and out.get('request_state') in ('closed', 'merged') else None)
            try:  # no request now: an older one must not make the new commit mergeable
                record_step(story[0], story[1], published_sha=out.get('published_sha'), pr=kept,
                            drop=('pr_skipped',) if kept else ('pr',) if no_tool else NO_PR,
                            # what `design merge` reads for a stopped story
                            published_ready={'sha': out.get('published_sha'), 'reasons': reasons},
                            pr_skipped=NO_TOOL if no_tool else None, session=sdir.name,
                            published_session=sdir.name,
                            published_status=st.get('status') or 'unknown',
                            published=common.now())
            except (FlowError, common.LockTimeout) as exc:
                die(f'published, but could not record it in flow.json: {exc}')
        elif url:
            if record_simple(meta.get('flow'), pr=url, branch=branch, base=base,
                             remote=out.get('remote'), session=sdir.name,
                             done=st.get('status') == 'done' and not replaced(),  # a draft of a failed run ends nothing
                             proof={},
                             **({'draft': True} if reasons else {}),
                             # wanted, but a reused request stayed ready, or the host has no drafts
                             **({'ready': True} if reasons and not draft else {}),
                             # not wanted, but the reused request is a draft
                             **({'stayed_draft': True} if draft and not reasons else {})):
                common.crash_point('publish.recorded')  # the flow is not done with no proof
                unproved = prove_simple(meta['flow'], folder, host, url, base, local)
        because = '; '.join(reasons) if draft else ''
        text = (f"Opened {'draft ' if draft else ''}pull request {out['pr']['url']} "
                f"({branch} into {base})" + (f' as a draft because: {because}' if because else '')
                if out['pr'] and out['pr'].get('created')
                else f"Updated pull request {out['pr']['url']}"
                + (f' (a draft because: {because})' if because else '')
                if out['pr']
                else f'Pushed {branch} to {out.get("remote")}' if out['pushed']
                else f'Did not publish {branch}')
        if j and logged(skipped):
            return {'logged': 'found'}
        log_decision(sdir, kind='decision', by='autopilot', text=text,
                     reason=skipped or (f'publish mode {mode}; base: {base_why}'),
                     **({'published': {'pr': url, 'pushed': out['pushed'], 'skipped': skipped}}
                        if ends_flow(complete) else {}),
                     **({'op_id': j.op_id, 'result': result_id(skipped)} if j else {}))
        return {'logged': True}

    def result_id(skipped):
        return journal.digest(local if out['pushed'] else None, (out['pr'] or {}).get('url'),
                              st.get('status'), skipped, reasons,
                              *(['unproved'] if unproved else []))

    def logged(skipped):
        """True when the last result line of this operation is this result."""
        mine = [d for d in common.read_jsonl(sdir / 'decisions.jsonl')
                if d.get('op_id') == j.op_id and 'result' in d]
        return bool(mine) and mine[-1]['result'] == result_id(skipped)

    def end_flow(complete):
        if ends_flow(complete):
            if getattr(args, 'conductor', False):  # it ends the flow after the last writes on the request
                out['flow_done'] = False
                return
            try:
                out['flow_done'] = close_run(meta.get('flow'), unless=lambda: replaced(fresh=True))
            except (FlowError, common.LockTimeout) as exc:
                die(f'published, but could not record it in flow.json: {exc}')

    def proved():
        """The result with why the request has no proof."""
        return {**out, **({'proof_problem': unproved} if unproved else {})}

    def finish(skipped=None, note=None, complete=True, **extra):
        # note shows as skipped, outside result_id: a rerun has none and must find the old line
        out.update(extra, skipped=skipped or note)
        if j is None:  # stopped before any change: nothing to journal
            record(skipped, complete)
            end_flow(complete)
            return emit(proved())
        recorded = j.mark('record')
        j.step('record', lambda: record(skipped, complete))
        if recorded:  # stopped at the end: the request can be closed or replaced since then
            record(skipped, complete)
        end_flow(complete)  # before the journal ends: a rerun after a kill does it too
        resumed = j.resumed
        j.finish()
        emit(dict(proved(), resumed=True) if resumed else proved())

    def no_request(reason, step=None):
        """Record why the run of a SIMPLE flow has no request (`record_no_request`); reason."""
        if not story:
            record_no_request(meta.get('flow'), branch, mode, reason, step)
        return reason

    def git(*argv, timeout=60, label=None):
        return common.run_quiet(['git', *argv], cwd=folder, timeout=timeout, label=label)

    body = None
    if mode == 'pr' and args.body_file:  # before any change: a bad file stops the publish
        try:
            body = Path(args.body_file).read_text(encoding='utf-8')
        except (OSError, UnicodeError) as exc:
            die(f'cannot read --body-file: {exc}')
    if mode == 'off':
        return finish(no_request('publish --mode off: the user asked to keep the branch local'))
    tip = branch_tip(meta['repo'], branch)
    if not tip:
        return finish(f'the run made no branch {branch}')
    if branch == base:
        return finish(no_request(f'the run worked on {base} itself: nothing to compare'))
    at_end = getattr(args, 'at_end', False)  # the conductor ends the flow with a failed run
    decided = [sdir.name, st.get('status'), st.get('ended')]  # the run that decides on a draft
    try:
        j = journal.begin(ops, 'publish', story[1] if story else None,
                          params={'branch': branch, 'mode': mode, 'base': base},
                          steps=PUBLISH_STEPS,
                          data={'tip': tip, 'asked': {'title': args.title, 'draft': args.draft,
                                                      'body': body, 'at_end': at_end}},
                          reconcile=lambda old: settle_older(sdir, old),
                          resume=lambda old: known_tip(old, folder, branch, tip) and (
                              not (story and old.mark('record'))
                              or old.data.get('decided') == decided))
    except journal.JournalError as exc:
        die(str(exc))
    # a rerun without these flags (the command of flow recover) keeps those of the first run
    asked = j.data.get('asked') or {}
    body = asked.get('body') if body is None else body
    at_end = at_end or asked.get('at_end')
    done = j.step('backlog', lambda: {'backlog': publish_backlog(meta, branch, folder),
                                      'tip': branch_tip(folder, branch)},
                  check=lambda: backlog_commit(folder, branch, j.data.get('tip')))
    out['backlog'], local = done['backlog'], done['tip']
    if out['backlog']:
        log_backlog(sdir, j.op_id, out['backlog'], branch)
    code, ahead = git('rev-list', '--count', f'{base}..{local}')
    if code != 0 and forced:  # else the flow would end with no request, as one with no commits
        die(f'cannot compare {branch} with {base}, the base branch of the flow: {base} is not a '
            'branch of this repository; make it again, then publish again')
    out['commits'] = int(ahead) if (ahead or '').isdigit() else None
    if not out['commits']:
        return finish(f'{branch} has no commits ahead of {base}')
    out['uncommitted'] = without_runner(porcelain_paths(folder))
    if mode == 'pr':
        # Decided once per run, after the backlog commit, so a later commit of the user changes
        # neither the draft nor result_id. --draft is no reason of the run: it is added live.
        if j.data.get('decided') != decided:
            # A newer run of the flow can have moved the branch after the conductor chose this
            # run: its commits are not checked by this run, so the request stays a draft.
            j.store(reasons=draft_reasons(meta, st, sdir, folder, branch, local)
                    + (['a newer run of the flow started: its commits are not checked']
                       if replaced(fresh=True) else []),
                    decided=decided)
        first = [NOT_ENDED] if at_end else \
            ['--draft was set'] if args.draft or asked.get('draft') else []
        reasons = first + j.data['reasons']
        out['draft_reasons'] = reasons
    # a story goes to the remote of its epic, also when another remote was added later
    recorded_remote = (load_flow(story[0])['epic'].get('remote')) if story else None
    remote, url = git_remote(folder, recorded_remote)
    out['remote'] = remote
    if not remote:
        return finish(no_request(
            'the repository has no git remote',
            f'add a remote (git remote add origin <url>), then run AP publish {sdir.name}'))
    def unreadable(why):
        """The server error line comes first: the conductor keeps only the start of a message."""
        die(f'cannot read the branches of {remote}: {prhost.error_line(why, 160)}: check the '
            'network and the login, then publish again')

    base_sha, why = remote_read(folder, remote, base) if story else ('unused', '')
    if base_sha is None:
        unreadable(why)
    if not base_sha:
        die(f'the integration branch {base} is not on {remote}: a story pull request goes '
            f'only into it; push it (git push -u {remote} {base}) and publish again')

    def drop_pr():
        # The push can reach the remote and then stop at any point: from here, an older commit
        # must not be mergeable. The record step records the request again.
        try:
            record_step(story[0], story[1], drop=NO_PR)
        except (FlowError, common.LockTimeout) as exc:
            die(f'cannot record the publish in flow.json: {exc}')
        return {}

    j.step('prepare', drop_pr if story else dict)

    @contextlib.contextmanager
    def held():
        """The Git lock of a remote write of a run with no story. `guard_stop` (the conductor): a
        stopping or stopped flow writes nothing. `flow stop` ends only when no command holds the
        lock, so a write that passed this check ends before the flow is `stopped`."""
        with git_guard(None if story else meta.get('flow'))():
            if getattr(args, 'guard_stop', False) and not story and meta.get('flow') \
                    and (load_flow(meta['flow']) or {}).get('state') in STOP_STATES:
                die(f"flow {meta['flow']} is stopping or stopped (flow stop): no remote write")
            yield

    seen = {}  # `tip`: the branch on the remote before the push

    def push():
        with held():
            # a labelled child: a kill leaves it at work, and the journal stores its pid
            code, msg = creation.push(meta.get('flow'), folder, remote, branch, local, local,
                                      seen['tip'], label='git-push')  # the checked commit
        if code != 0:
            raise PushFailed('git push failed (never forced): ' + prhost.error_line(msg, 200))
        return {'sha': local}

    def on_remote():
        there, why = remote_read(folder, remote, branch)
        if there is None:  # unclear: never push again blindly
            unreadable(why)
        seen['tip'] = there
        if there != local:
            return None
        creation.on_remote(meta.get('flow'), folder, remote, branch, there)
        return {'sha': local}

    try:
        j.step('push', push, check=on_remote)
    except PushFailed as exc:
        return finish(str(exc), complete=False)
    except (FlowError, common.LockTimeout) as exc:
        die(str(exc))

    def record_push():
        git('branch', f'--set-upstream-to={remote}/{branch}', branch)  # -u needs a branch name
        if not story:
            return {}
        try:  # kept also when the pull request step stops the publish
            record_step(story[0], story[1], published_sha=local, session=sdir.name)
        except (FlowError, common.LockTimeout) as exc:
            die(f'pushed, but could not record it in flow.json: {exc}')
        return {'published_sha': local}

    j.step('record-push', record_push)
    out['pushed'] = True
    if story:  # the commit this publish pushed, not a later push: design merge merges it
        out['published_sha'] = local
    if mode != 'pr':
        no_request(f'publish mode {mode}: the branch is pushed, with no pull request')
        return finish()
    host, why = prhost.pr_tool(folder, url)
    no_tool = bool(why)
    if not story:
        if remote_sha(folder, remote, base) == '':
            if not forced:
                default = (default_branch(meta['repo']) or '').removeprefix('origin/')
                base, base_why = default, f'{out["base"]} is not on {remote}: the default branch'
                out.update(base=base, base_why=base_why)
            elif not why:
                die(f'the base branch {base} of the flow is not on {remote}: the final pull '
                    f'request goes only into it; push it (git push -u {remote} {base}) and publish '
                    'again')
    title = args.title or asked.get('title') \
        or pr_title(st.get('plan_file') or meta['target'], branch)
    draft = bool(reasons)
    if body is None and story:
        body = (f"Story {story[1]} of the epic `{meta.get('design') or 'design'}`: "
                f'implements `{Path(meta["target"]).name}` (autopilot run {sdir.name}).\n')
    elif body is None:
        body = f'Implements `{Path(meta["target"]).name}` (autopilot run {sdir.name}).\n'
    if draft and not at_end:  # else `finalpr` writes why, and it takes that text away again
        body = body.rstrip('\n') + '\n\nDraft because:\n' + ''.join(f'- {r}\n' for r in reasons)

    def remember(pr):
        """The identity of the request goes into flow.json at once: a later publish reads it."""
        if pr:
            try:
                prhost.remember(meta.get('flow'), branch, base, pr['url'])
            except (FlowError, common.LockTimeout) as exc:
                die(f'pushed, but could not record the pull request in flow.json: {exc}')

    def find_pr():
        """The request of the branch that this publish respects (`prhost.existing_pr`): the one
        that it reuses, or the reason of no new one. None when a new one may open. One that an
        earlier run of this operation created (the journal holds its intent) counts as created
        by it. A story publish by hand, and a run with no flow, see only an open request. The
        conductor and the final request of a flow (a run with no story) read it in each state."""
        if why:
            return None
        every = by_model or getattr(args, 'conductor', False) or (not story and meta.get('flow'))
        pr, blocked = prhost.existing_pr(
            meta.get('flow'), folder, host, branch, url, base, local if every else None,
            strict=bool(story), final=not story)
        if not pr and not blocked and not story:  # one final request, also for another branch
            blocked = other_final_request(meta.get('flow'), folder, branch, url, base)
        if blocked:
            return {'pr': None, **blocked}
        if not pr:
            return None
        if j.data.get('pr_create'):
            pr = dict(pr, created=True)
        remember(pr)
        return {'pr': pr, 'skipped': None}

    def create():
        if why:
            return {'pr': None, 'skipped': why}
        if not story:  # a later run on another branch finds the request after a kill
            intend_simple(meta.get('flow'), folder, host, branch, url, base)
        with held():
            j.store(pr_create=True)  # the intent: a rerun that finds the request knows it is ours
            pr, skipped = prhost.create_pr(folder, host, url, branch, base, title, body, draft,
                                           normal=at_end, watch=watch)  # normal: visible work
        remember(pr)  # before the step ends: a kill from here finds it in flow.json or on the host
        return {'pr': pr, 'skipped': skipped}

    stored = j.mark('pull-request') is not None
    try:
        # a run with no story ends in the final request of its flow: every session of it waits for a
        # create that a killed command left at work
        with prhost.final_request(None if story else meta.get('flow')) as watch:
            made = j.step('pull-request', create, check=find_pr)
            if stored and made['pr'] and not why:  # it can be closed or have a new base by now
                first = made['pr']['url']
                made = find_pr() or {'pr': None,
                                     'skipped': f'{first} is not open any more: publish again'}
                if made['pr'] and made['pr']['url'] != first:
                    made['pr']['created'] = False  # a replacement that this publish did not open
    except prhost.BaseMismatch as exc:  # only a story: an older record must not stay mergeable
        drop_pr()
        die(str(exc))
    except (prhost.PrLookupError, FlowError) as exc:
        die(str(exc))
    pr, skipped, note = made['pr'], made['skipped'], None
    if why:
        tool = prhost.TOOLS.get(host)
        fix = f', or install and log in to {tool}, then run AP publish {sdir.name}' if tool else ''
        no_request(why, f'open a pull request of {branch} into {base} on the host{fix}')
    # after the step: a draft of an older run, also one that the journal stored, becomes ready
    if story and not draft and pr and pr.get('draft'):
        skipped = prhost.mark_ready(folder, host, pr['url'])
        pr = dict(pr, draft=bool(skipped))
    if reasons and pr and pr.get('created') and pr.get('draft'):
        note = 'opened as a draft: ' + '; '.join(reasons)
    return finish(skipped, note=note, complete=bool(pr or why), pr=pr,
                  **{k: made[k] for k in ('request_state', 'request_url', 'request_step')
                     if k in made})
